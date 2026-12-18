"""Regression tests for composed workflows and streamed planner decisions."""
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import select
from app.agent.events import EventBus
from app.agent.intent_router import desktop_plan
from app.agent.orchestrator import AgentOrchestrator
from app.config import Settings
from app.database.base import Base
from app.database.models import Task, ExecutionStep, TaskEvent
from app.database.session import create_engine, create_session_factory
from app.llm.contracts import ChatRequest, ChatMessage
from app.llm.ollama import OllamaProvider
from app.llm.errors import ProviderError, ProviderTimeoutError
from app.llm.manager import LLMManager
from app.tools.desktop.named import OpenNamedWindowTool, SwitchNamedWindowTool, ReadWindowTextTool
from app.tools.registry import ToolRegistry
from app.tools.base import ToolContext, ToolServices, ToolPermanentError
from test_agent_phase7h import win


class RouterTests(unittest.TestCase):
    def test_composition_and_redundancy(self):
        for text in (
            "open notepad and Switch to Notepad and read its text.",
            "open notepad and read its text.",
            "Please open Notepad, then read its text.",
            "Open Notepad and then read the text displayed in the active window.",
            "Open Paint and read its text.",
            "Open Antigravity app and read its text.",
        ):
            with self.subTest(text=text):
                plan = desktop_plan(text)
                self.assertEqual([s.tool_id for s in plan.steps],
                                 ["desktop.open_named_window", "desktop.read_window_text"])
                self.assertEqual(plan.steps[1].rationale, f"bind_verified_window:{plan.steps[0].step_id}")
                self.assertEqual(plan.steps[1].depends_on,[plan.steps[0].step_id])

    def test_complete_parse_or_no_direct_action(self):
        for instruction in (
            "open notepad and read its text and delete everything",
            "open notepad and type a sentence",
            "open the file resume.pdf",
            "open notepad.exe",
            "open Notepad with administrator access",
            "open Chrome and visit https://example.com",
            "read its text",
            "Open Gmail",
        ):
            with self.subTest(instruction=instruction):
                self.assertIsNone(desktop_plan(instruction))
        self.assertEqual(desktop_plan("Switch to Antigravity app.").steps[0].tool_id,"desktop.switch_named_window")
        self.assertEqual(desktop_plan('Open Notepad and type "Hello World".').steps[0].tool_id,"desktop.compound_action")


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(data_dir=Path(self.tmp.name),enable_desktop_automation=True)
        self.engine = create_engine(self.settings)
        async with self.engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        self.sf = create_session_factory(self.engine)
        self.registry = ToolRegistry()
        for tool in (OpenNamedWindowTool, SwitchNamedWindowTool, ReadWindowTextTool):
            self.registry.register(tool)
        self.model = N(list_models=AsyncMock(side_effect=AssertionError("model not needed")),
                       chat=AsyncMock(side_effect=AssertionError("model not needed")))
        self.notepad = win(22,"Untitled — Notepad","Notepad.exe")
        self.other = win(87,"PersonalOS AI","chrome.exe")

    async def asyncTearDown(self):
        await self.engine.dispose()
        self.tmp.cleanup()

    async def run_task(self, instruction, mgr):
        async with self.sf() as s:
            task = Task(public_id=uuid.uuid4().hex,instruction=instruction,status="queued",max_seconds=60,max_iterations=12)
            s.add(task)
            await s.commit()
            tid = task.id
        orchestrator = AgentOrchestrator(session_factory=self.sf,settings=self.settings,registry=self.registry,
                manager=self.model,event_bus=EventBus(),desktop_manager=mgr)
        with patch("app.tools.desktop.named.check_uia_available",return_value=(True,None)):
            await orchestrator.run(tid)
        async with self.sf() as s:
            task = await s.get(Task,tid)
            steps = list((await s.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid).order_by(ExecutionStep.step_index))).all())
            events = list((await s.scalars(select(TaskEvent).where(TaskEvent.task_id==tid))).all())
        return task,steps,events

    async def test_cold_open_wait_read_no_model(self):
        # App is not running at either check. A later window snapshot returns
        # the actual app after launch (packaged launcher PID can differ).
        mgr = N(list_windows=AsyncMock(side_effect=[[],[],[],[self.notepad]]),
                launch_builtin=AsyncMock(return_value=(123456,"notepad.exe")),
                get_active_window=AsyncMock(side_effect=[self.other,self.notepad,self.notepad,self.notepad]),
                get_window=AsyncMock(return_value=self.notepad),activate_window=AsyncMock(),
                read_visible_window_text=AsyncMock(return_value=("Hello World",False)))
        task,steps,events = await self.run_task("open notepad and Switch to Notepad and read its text.",mgr)
        self.assertEqual(task.status,"completed",task.result_summary)
        self.assertEqual([step.tool_name for step in steps],["desktop.open_named_window","desktop.read_window_text"])
        self.assertTrue(steps[0].output_json["launched"])
        self.assertEqual(steps[1].output_json["text"],"Hello World")
        self.assertEqual(steps[1].input_json["expected_handle"],self.notepad.handle)
        self.assertEqual(steps[1].input_json["expected_process_id"],self.notepad.process_id)
        mgr.launch_builtin.assert_awaited_once_with("notepad")
        mgr.activate_window.assert_awaited_once_with(self.notepad.handle)
        mgr.read_visible_window_text.assert_awaited_once_with(self.notepad.handle,8000)
        self.model.chat.assert_not_awaited()
        self.assertIn("direct_route",[e.payload.get("stage") for e in events])

    async def test_open_existing_no_duplicate(self):
        mgr = N(list_windows=AsyncMock(return_value=[self.notepad]),launch_builtin=AsyncMock(),
                get_active_window=AsyncMock(return_value=self.notepad),activate_window=AsyncMock(),
                read_visible_window_text=AsyncMock(return_value=("Existing document text",False)))
        task,steps,_ = await self.run_task("open notepad and read its text.",mgr)
        self.assertEqual(task.status,"completed",task.result_summary)
        self.assertTrue(steps[0].output_json["reused_existing"])
        self.assertEqual(steps[1].output_json["text"],"Existing document text")
        mgr.launch_builtin.assert_not_awaited()
        self.model.chat.assert_not_awaited()

    async def test_same_app_different_window_is_not_read(self):
        second = win(33,"Other document — Notepad","Notepad.exe")
        mgr = N(list_windows=AsyncMock(return_value=[self.notepad]),launch_builtin=AsyncMock(),
                get_active_window=AsyncMock(side_effect=[self.notepad,self.notepad,second]),
                read_visible_window_text=AsyncMock())
        task,steps,_ = await self.run_task("open notepad and read its text.",mgr)
        self.assertEqual(task.status,"failed",task.result_summary)
        self.assertIn("previously verified window",task.result_summary)
        mgr.read_visible_window_text.assert_not_awaited()
        self.model.chat.assert_not_awaited()

    async def test_generic_installed_app_uses_metadata_not_title(self):
        app = N(app_id="verified-editor",display_name="Example Editor",executable_path=r"C:\Programs\Example\editor.exe")
        actual = win(46,"Untitled document","editor.exe")
        unrelated = win(57,"Example Editor — Chrome","chrome.exe")
        mgr = N(list_windows=AsyncMock(side_effect=[[unrelated],[unrelated],[unrelated],[unrelated,actual]]),
                list_installed_apps=AsyncMock(return_value=[app]),launch_installed=AsyncMock(return_value=(0,"shortcut")),
                get_active_window=AsyncMock(return_value=actual),activate_window=AsyncMock(),
                read_visible_window_text=AsyncMock(return_value=("Test document",False)))
        task,steps,_ = await self.run_task("open Example Editor and read its text.",mgr)
        self.assertEqual(task.status,"completed",task.result_summary)
        mgr.launch_installed.assert_awaited_once_with("verified-editor")
        mgr.read_visible_window_text.assert_awaited_once_with(actual.handle,8000)
        self.assertNotEqual(steps[0].output_json["window"]["handle"],unrelated.handle)

    async def test_ambiguous_running_windows_no_launch_or_read(self):
        second = win(33,"Other — Notepad","Notepad.exe")
        mgr = N(list_windows=AsyncMock(return_value=[self.notepad,second]),
                launch_builtin=AsyncMock(),read_visible_window_text=AsyncMock())
        task,steps,_ = await self.run_task("open notepad and read its text.",mgr)
        self.assertEqual(task.status,"failed",task.result_summary)
        self.assertIn("Several windows",task.result_summary)
        mgr.launch_builtin.assert_not_awaited()
        mgr.read_visible_window_text.assert_not_awaited()


class FakeStream(httpx.AsyncByteStream):
    def __init__(self, frames):
        self.frames = frames
        self.closed = False

    async def __aiter__(self):
        for frame in self.frames:
            if isinstance(frame, Exception):
                raise frame
            yield (json.dumps(frame)+"\n").encode("utf-8")

    async def aclose(self):
        self.closed = True


class PlannerStreamTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, frames, *, status=200):
        stages, requests = [], []
        req = ChatRequest(model="qwen3.5:4b",messages=[ChatMessage(role="user",content="return JSON")],
                          think=False,response_mode="json",context_length=2048,output_limit=64)
        stream = FakeStream(frames)
        def respond(request):
            requests.append(json.loads(request.content))
            return httpx.Response(status,stream=stream)
        async def progress(stage,message):
            stages.append((stage,message))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as client:
            provider = OllamaProvider(base_url="http://127.0.0.1:11434",client=client,timeout_seconds=1)
            try:
                result = await provider.chat_planner(req,progress=progress)
                return result,stages,requests,stream
            except ProviderError as error:
                return error,stages,requests,stream

    async def test_stream_complete_decision_and_progress(self):
        result,stages,requests,stream = await self.request([
            {"message":{"thinking":"internal data never in progress"},"done":False},
            {"message":{"content":'{"action":'},"done":False},
            {"message":{"content":'"done","message":"ok"}'},"done":False},
            {"done":True,"eval_count":12,"prompt_eval_count":40,"load_duration":1000000}
        ])
        self.assertEqual(json.loads(result.message.content)["action"],"done")
        self.assertEqual(result.usage.completion_tokens,12)
        self.assertTrue(requests[0]["stream"])
        self.assertFalse(requests[0]["think"])
        self.assertEqual(requests[0]["options"]["num_ctx"],2048)
        self.assertEqual([s for s,m in stages],["model_wait_token","model_generating","model_decision_ready"])
        self.assertFalse(any("internal data" in m for s,m in stages))
        self.assertTrue(stream.closed)

    async def test_timeout_before_first_token(self):
        result,stages,_,stream = await self.request([httpx.ReadTimeout("silent runner")])
        self.assertIsInstance(result,ProviderTimeoutError)
        self.assertEqual(result.code,"planner_stream_timeout")
        self.assertIn("first generated token",result.message)
        self.assertEqual([s for s,m in stages],["model_wait_token"])
        self.assertTrue(stream.closed)

    async def test_timeout_after_partial_output_no_decision(self):
        result,stages,_,stream = await self.request([
            {"message":{"content":'{"action":"tool"'},"done":False},
            httpx.ReadTimeout("stalled")])
        self.assertIsInstance(result,ProviderTimeoutError)
        self.assertIn("after output began",result.message)
        self.assertNotIn("model_decision_ready",[s for s,m in stages])
        self.assertTrue(stream.closed)

    async def test_truncated_stream_rejected(self):
        result,stages,_,stream = await self.request([{"message":{"content":'{"action":"done","message":"ok"}'},"done":False}])
        self.assertIsInstance(result,ProviderError)
        self.assertEqual(result.code,"incomplete_model_response")
        self.assertTrue(stream.closed)

    async def test_runner_failure_remains_clear(self):
        result,stages,_,stream = await self.request([{"error":"model runner forcibly closed"}],status=500)
        self.assertIsInstance(result,ProviderError)
        self.assertEqual(result.code,"model_runner_failed")
        self.assertTrue(stream.closed)
