"""Phase 8A tests: actual coordinator/manager, simulated Win32 boundaries."""
import asyncio
import dataclasses
import unittest
from unittest.mock import Mock, AsyncMock
from pathlib import Path
import tempfile

import httpx
from fastapi import FastAPI

from app.api.v1.desktop import router
from app.config import Settings
from app.database.enums import DesktopWindowState, ObservationStatus
from app.desktop.contracts import WindowInfo
from app.desktop.errors import DesktopActionError, DesktopStoppedError, DesktopProtectedWindowError
from app.desktop.manager import DesktopManager
from app.tools.base import ToolContext, ToolServices
from app.tools.desktop.named import SwitchNamedWindowTool, OpenNamedWindowTool
from app.tools.executor import invoke_tool
from app.tools.registry import ToolRegistry


def window(handle=101, pid=201, title="Editor — Project", protected=False):
    return WindowInfo(handle, title, pid, "Editor.exe", "Editor", False, True,
                      DesktopWindowState.NORMAL, None, protected)


class NativeWindows:
    def __init__(self):
        self.target = window()
        self.active = dataclasses.replace(window(88, 902, "Other"), process_name="Other.exe")
        self.calls = 0
        self.refuse = True

    def get_window(self, handle):
        return self.target if self.target and handle == self.target.handle else None

    def get_active_window(self):
        return self.active

    def list_windows(self):
        return [w for w in (self.target, self.active) if w and
                (w is self.target or not self.target or w.handle != self.target.handle)]

    def activate(self, hwnd, *, expected_pid, expected_title):
        assert (hwnd, expected_pid, expected_title) == (self.target.handle, self.target.process_id, self.target.title)
        self.calls += 1
        if self.refuse:
            raise DesktopActionError("Windows declined", code="activate_failed")
        self.active = self.target


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.native = NativeWindows()
        self.settings = Settings(data_dir=Path(self.tmp.name), enable_desktop_automation=True,
                                 desktop_focus_wait_seconds=1.5)
        self.mgr = DesktopManager(settings=self.settings, windows=self.native)
        self.progress = AsyncMock()
        self.registry = ToolRegistry()
        self.context = ToolContext(self.settings, None, self.registry,
                                    ToolServices(desktop_manager=self.mgr), self.progress)

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def pending(self):
        for _ in range(150):
            req = self.mgr.focus.snapshot()
            if req:
                return req
            await asyncio.sleep(.01)
        self.fail("No pending handoff")

    async def switch(self):
        return await invoke_tool(tool_cls=SwitchNamedWindowTool, raw_arguments={"name": "Editor"},
                                 context=self.context, timeout_override=1)

    async def test_verified_normal_activation_no_handoff(self):
        self.native.refuse = False
        result = await self.switch()
        self.assertEqual(result.status, ObservationStatus.SUCCEEDED)
        self.assertEqual(self.native.calls, 1)
        self.assertIsNone(self.mgr.focus.snapshot())
        self.assertTrue(result.output["verified"])

    async def test_refusal_same_call_resumes_once(self):
        task = asyncio.create_task(self.switch())
        req = await self.pending()
        self.assertEqual((req["handle"], req["process_id"]), (101, 201))
        self.assertFalse(task.done())
        # Real action guard blocks unrelated desktop writes while waiting.
        with self.assertRaisesRegex(DesktopActionError, "handoff"):
            await self.mgr.launch_builtin("notepad")
        self.native.active = self.native.target
        result = await task
        self.assertEqual(result.status, ObservationStatus.SUCCEEDED)
        self.assertEqual(self.native.calls, 1)
        self.assertIsNone(self.mgr.focus.snapshot())
        stages = [c.args[0] for c in self.progress.await_args_list]
        self.assertIn("desktop_focus_required", stages)
        self.assertIn("desktop_focus_resumed", stages)

    async def test_wrong_foreground_never_resumes(self):
        self.mgr.focus.seconds = .35
        task = asyncio.create_task(self.switch())
        await self.pending()
        self.native.active = window(101, 333, "Editor — Project")
        result = await task
        self.assertEqual(result.error_code, "focus_timeout")
        self.assertFalse(result.retry_safe)
        self.assertEqual(self.native.calls, 1)
        self.assertIsNone(self.mgr.focus.snapshot())

    async def test_changed_target_refuses(self):
        task = asyncio.create_task(self.switch())
        await self.pending()
        self.native.target = dataclasses.replace(self.native.target, process_id=555)
        result = await task
        self.assertEqual(result.error_code, "focus_target_changed")
        self.assertEqual(self.native.calls, 1)
        self.assertIsNone(self.mgr.focus.snapshot())

    async def test_protected_window_change_refuses(self):
        task = asyncio.create_task(self.switch())
        await self.pending()
        self.native.target = dataclasses.replace(self.native.target, is_protected=True)
        result = await task
        self.assertEqual(result.error_code, "protected_window")
        self.assertIsNone(self.mgr.focus.snapshot())

    async def test_cancel_clears_request(self):
        task = asyncio.create_task(self.switch())
        await self.pending()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNone(self.mgr.focus.snapshot())
        self.assertEqual(self.native.calls, 1)

    async def test_emergency_stop_clears_request(self):
        task = asyncio.create_task(self.switch())
        await self.pending()
        self.mgr.safety.activate(5)
        self.assertIsNone(self.mgr.focus.snapshot())
        result = await task
        self.assertEqual(result.error_code, "emergency_stop")
        self.assertIsNone(self.mgr.focus.pending)

    async def test_disabled_handoff_fails_immediately(self):
        self.mgr.focus.seconds = 0
        result = await self.switch()
        self.assertEqual(result.error_code, "activate_failed")
        self.assertIsNone(self.mgr.focus.snapshot())

    async def test_cold_launch_is_not_repeated_after_focus_denial(self):
        # Built-in launch with actual manager and fake native launcher.
        self.native.target = None
        def launch(name):
            self.native.target = dataclasses.replace(window(title="Untitled — Notepad"), process_name="Notepad.exe")
            return 201, "Notepad.exe"
        self.mgr.launcher = Mock()
        self.mgr.launcher.launch_builtin.side_effect = launch
        task = asyncio.create_task(invoke_tool(tool_cls=OpenNamedWindowTool,
                            raw_arguments={"name":"Notepad"}, context=self.context))
        await self.pending()
        self.native.active = self.native.target
        result = await task
        self.assertEqual(result.status, ObservationStatus.SUCCEEDED)
        self.assertTrue(result.output["launched"])
        self.mgr.launcher.launch_builtin.assert_called_once_with("notepad")
        self.assertEqual(self.native.calls, 1)

    async def test_companion_api_token_loopback_and_cleanup(self):
        app = FastAPI()
        app.include_router(router)
        app.state.run_token = "test-local-token"
        app.state.desktop_manager = self.mgr
        task = asyncio.create_task(self.switch())
        req = await self.pending()
        headers = {"X-PersonalOS-Token": app.state.run_token}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 5000)),
                                     base_url="http://test") as client:
            self.assertEqual((await client.get("/desktop/focus")).status_code, 403)
            response = await client.get("/desktop/focus", headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["request"]["request_id"], req["request_id"])
            self.assertEqual(response.headers["cache-control"], "no-store")
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertIsNone((await client.get("/desktop/focus", headers=headers)).json()["request"])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.0.2.1", 5000)),
                                     base_url="http://test") as client:
            self.assertEqual((await client.get("/desktop/focus", headers=headers)).status_code, 403)
