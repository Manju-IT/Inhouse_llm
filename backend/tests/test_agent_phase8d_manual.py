"""Independent backend/frontend runtime, fixed local helpers and API access."""
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import Mock, AsyncMock, patch
from types import SimpleNamespace as N
import sys
from fastapi import FastAPI
import httpx
from app.desktop.local_helpers import LocalHelperRuntime, PROBE_TITLE, BACKEND_ROOT, is_probe_name, _module_process
from app.desktop.errors import DesktopActionError
from app.desktop.ocr_probe import run_probe
from app.config import Settings
from app.api.v1.desktop import router
from app.tools.desktop.named import SwitchNamedWindowTool
from app.tools.base import ToolContext, ToolServices, ToolPermanentError
from app.tools.registry import ToolRegistry
from app.agent.intent_router import desktop_plan
from test_agent_phase7h import win

class HelperTests(TestCase):
    def test_reserved_exact(self):
        self.assertTrue(is_probe_name("  personalOS   visual PROBE  "))
        self.assertFalse(is_probe_name("Other PersonalOS Visual Probe"))
        self.assertFalse(is_probe_name("PersonalOS Visual Probe.exe"))

    def test_on_demand_fixed_module_and_reuse(self):
        runtime = LocalHelperRuntime()
        w = win(22, PROBE_TITLE, "python.exe")
        process = Mock(pid=w.process_id)
        process.poll.return_value = None
        ps = Mock()
        ps.children.return_value = []
        check = Mock()
        with patch.object(runtime, "availability", return_value=(True,None)), \
             patch("app.desktop.local_helpers.subprocess.Popen", return_value=process) as spawn, \
             patch("app.desktop.local_helpers.psutil.Process", return_value=ps):
            spawn.assert_not_called()
            self.assertEqual(runtime.open("probe", Mock(side_effect=[[],[w]]), check), (w,True))
            self.assertEqual(runtime.open("probe", Mock(return_value=[w]), check), (w,False))
            spawn.assert_called_once()
            self.assertEqual(spawn.call_args.args[0], [sys.executable,"-m","app.desktop.visual_fixture"])
            self.assertEqual(spawn.call_args.kwargs["cwd"],str(BACKEND_ROOT))
            self.assertFalse(spawn.call_args.kwargs["shell"])
            runtime.close()
            process.terminate.assert_called_once()
        self.assertGreater(check.call_count,0)

    def test_reuse_external_only_if_verified(self):
        runtime = LocalHelperRuntime()
        w = win(22, PROBE_TITLE, "python.exe")
        p = Mock()
        p.cmdline.return_value = ["python.exe","-m","app.desktop.visual_fixture"]
        p.cwd.return_value = str(BACKEND_ROOT)
        p.exe.return_value = "python.exe"
        with patch.object(runtime,"availability",return_value=(True,None)), \
             patch("app.desktop.local_helpers.psutil.Process",return_value=p), \
             patch("app.desktop.local_helpers.subprocess.Popen") as spawn:
            self.assertTrue(_module_process(w.process_id,"app.desktop.visual_fixture",()))
            self.assertEqual(runtime.open("probe",lambda:[w],Mock()),(w,False))
            p.cmdline.return_value = ["python.exe","unrelated.py"]
            with self.assertRaisesRegex(DesktopActionError,"unverified"):
                runtime.open("probe",lambda:[w],Mock())
            with self.assertRaisesRegex(DesktopActionError,"Multiple"):
                runtime.open("probe",lambda:[w,w],Mock())
            spawn.assert_not_called()
            runtime.close()
            p.terminate.assert_not_called()

    def test_previous_launch_timeout_not_repeated(self):
        runtime=LocalHelperRuntime()
        p=Mock(pid=42)
        p.poll.return_value=None
        with patch.object(runtime,"availability",return_value=(True,None)), \
             patch("app.desktop.local_helpers.subprocess.Popen",return_value=p) as spawn:
            for _ in range(2):
                with self.assertRaisesRegex(DesktopActionError,"did not show"):
                    runtime.open("probe",lambda:[],Mock(),timeout=0)
            spawn.assert_called_once()

    def test_no_arbitrary_module_or_port(self):
        runtime=LocalHelperRuntime()
        with patch.object(runtime,"availability",return_value=(True,None)), \
             patch("app.desktop.local_helpers.subprocess.Popen") as spawn:
            with self.assertRaisesRegex(DesktopActionError,"Unknown"):
                runtime.open("notepad",lambda:[],Mock())
            for port in [0, 65536, "http://example.com", True]:
                with self.assertRaisesRegex(DesktopActionError,"Invalid"):
                    runtime.open("companion",lambda:[],Mock(),port=port)
            spawn.assert_not_called()

    def test_cancel_before_launch(self):
        runtime=LocalHelperRuntime()
        with patch.object(runtime,"availability",return_value=(True,None)), \
             patch("app.desktop.local_helpers.subprocess.Popen") as spawn:
            with self.assertRaisesRegex(DesktopActionError,"stopped"):
                runtime.open("probe",lambda:[],Mock(side_effect=DesktopActionError("stopped")))
            spawn.assert_not_called()

class RouteTests(IsolatedAsyncioTestCase):
    async def test_original_objective_retains_preview_and_approval(self):
        plan=desktop_plan('Switch to PersonalOS Visual Probe and visually click "Run Probe".')
        self.assertIsNotNone(plan)
        self.assertEqual([s.tool_id for s in plan.steps],["desktop.switch_named_window","desktop.prepare_action","desktop.execute_prepared_action"])
        self.assertTrue(is_probe_name(plan.steps[0].tool_input["name"]))
        self.assertEqual(plan.steps[1].tool_input["strategy"],"visual")
        self.assertEqual(plan.steps[1].tool_input["label"],"Run Probe")
        self.assertEqual(plan.steps[2].tool_input["proposal_id"],"$prepared_action")

    async def test_exact_probe_switch_and_ordinary_switch_unchanged(self):
        w=win(22,PROBE_TITLE,"python.exe")
        mgr=N(ensure_visual_probe=AsyncMock(return_value=(w,True)),get_active_window=AsyncMock(return_value=w),list_windows=AsyncMock(return_value=[]))
        context=ToolContext(settings=Settings(enable_desktop_automation=True),session_factory=Mock(),registry=ToolRegistry(),services=ToolServices(desktop_manager=mgr))
        tool=SwitchNamedWindowTool()
        result=await tool.execute(tool.input_schema(name=PROBE_TITLE),context)
        self.assertTrue(result.verified)
        self.assertEqual(result.window.title,PROBE_TITLE)
        mgr.ensure_visual_probe.assert_awaited_once()
        mgr.list_windows.assert_not_awaited()
        with self.assertRaisesRegex(ToolPermanentError,"No running window"):
            await tool.execute(tool.input_schema(name="Other application"),context)
        mgr.ensure_visual_probe.assert_awaited_once()

    async def test_loopback_and_token_required(self):
        w=win(22,PROBE_TITLE,"python.exe")
        app=FastAPI()
        app.include_router(router)
        mgr=N(feature_enabled=lambda:True,ensure_visual_probe=AsyncMock(return_value=(w,True)),
              open_optional_companion=AsyncMock(return_value=(w,False)),run_ocr_diagnostic=AsyncMock(return_value={"passed":True}))
        app.state.desktop_manager=mgr
        app.state.run_token="current"
        for address, token, expected in [("10.0.0.1","current",403),("127.0.0.1","wrong",403),("127.0.0.1",None,403),("127.0.0.1","current",200)]:
            headers={"X-PersonalOS-Token":token} if token else {}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=(address,1234)),base_url="http://127.0.0.1:9876") as client:
                response=await client.post("/desktop/diagnostics/probe",headers=headers)
                self.assertEqual(response.status_code,expected,response.text)
        mgr.ensure_visual_probe.assert_awaited_once()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://127.0.0.1:9876") as client:
            response=await client.post("/desktop/diagnostics/companion",headers={"X-PersonalOS-Token":"current","Host":"example.com:9999"})
            self.assertEqual(response.status_code,200,response.text)
            mgr.open_optional_companion.assert_awaited_once_with(9876)
            response=await client.post("/desktop/diagnostics/ocr",headers={"X-PersonalOS-Token":"current"})
            self.assertEqual(response.json(),{"passed":True})
