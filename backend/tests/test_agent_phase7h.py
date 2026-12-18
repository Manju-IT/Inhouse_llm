"""Phase 7H tests: standard-library runner, real SQLite orchestration + mocks.

Run: python -m unittest discover -s tests -p test_agent_phase7h.py -v
"""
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
from app.agent.recovery import decide_resume, ResumeAction
from app.agent.model_options import planner_think
from app.config import Settings
from app.database.base import Base
from app.database.models import Task, ExecutionStep, RecoveryCheckpoint
from app.database.session import create_engine, create_session_factory
from app.desktop.visible_text import collect_visible_text
from app.llm.contracts import ModelMetadata, ModelCapabilities, ChatRequest, ChatMessage
from app.llm.manager import LLMManager
from app.llm.ollama import OllamaProvider
from app.tools.desktop.named import SwitchNamedWindowTool, ReadWindowTextTool, resolve_windows
from app.tools.desktop.launcher import LaunchNamedAppTool
from app.tools.desktop.discovery import ListInstalledAppsTool
from app.tools.registry import ToolRegistry
from app.tools.base import ToolContext, ToolServices, ToolPermanentError


def win(hwnd=22, title="Workspace — Antigravity", process="Antigravity.exe", **kw):
    fields = dict(handle=hwnd, title=title, process_name=process, process_id=hwnd+500,
        class_name="MockWindow", is_active=False, is_visible=True, is_protected=False,
        state=N(value="normal"), bounds=None)
    return N(**(fields | kw))


def node(role, name="", children=(), *, password=False, hidden=False, visible_text=None):
    n = N(element_info=N(element=N(CurrentIsPassword=password, CurrentIsOffscreen=hidden),
        control_type=role, name=name), children=lambda: list(children))
    if visible_text is not None:
        n.iface_text = N(GetVisibleRanges=lambda: N(Length=1, GetElement=lambda _: N(GetText=lambda count: visible_text[:count])))
    return n


class UnitTests(unittest.TestCase):
    def test_routes(self):
        self.assertEqual(desktop_plan("Read the text displayed in the active window.").steps[0].tool_id, "desktop.read_window_text")
        self.assertEqual(desktop_plan("Switch to Antigravity app.").steps[0].tool_input, {"name":"antigravity"})
        self.assertEqual(desktop_plan("Activate Visual Studio Code.").steps[0].tool_input, {"name":"visual studio code"})
        self.assertIsNone(desktop_plan("Switch to Antigravity and type hello"))
        plan = desktop_plan("Switch to Notepad and read its text.")
        self.assertEqual([s.tool_id for s in plan.steps],["desktop.switch_named_window","desktop.read_window_text"])
        self.assertEqual(plan.steps[1].tool_input,{"expected_name":"notepad"})
        self.assertEqual(desktop_plan("Open Calculator and calculate 125 multiplied by 24.").steps[0].tool_id, "desktop.compound_action")

    def test_name_resolution(self):
        a, b = win(), win(10, "Another program", "other.exe")
        self.assertEqual(resolve_windows([a,b],"Antigravity"), [a])
        self.assertEqual(resolve_windows([a,b],"Workspace"), [a])
        self.assertEqual(resolve_windows([a,b],"gravity"), [])
        self.assertEqual(len(resolve_windows([a,win(25)],"antigravity")), 2)
        self.assertEqual(resolve_windows([win(is_protected=True)],"antigravity"), [])

    def test_visible_ranges_and_passwords(self):
        root = node("Window", children=[node("Text","Hello"), node("Document", visible_text="Visible text"),
            node("Edit", visible_text="SECRET", password=True, children=[node("Text","SECRET")]),
            node("Text","Hidden",hidden=True), node("Edit","field",visible_text=None)])
        text, limited = collect_visible_text(root, 1000)
        self.assertEqual(text, "Hello\nVisible text")
        self.assertTrue(limited)
        self.assertNotIn("SECRET",text)
        text, limited = collect_visible_text(node("Text","x"*1000), 100)
        self.assertEqual(len(text),100)
        self.assertTrue(limited)

    def test_thinking_flag(self):
        self.assertIs(planner_think("qwen3.5:4b"), False)
        self.assertIs(planner_think("qwen3:8b"), False)
        self.assertIsNone(planner_think("qwen:7b"))
        provider = OllamaProvider(base_url="http://127.0.0.1:11434", client=None, timeout_seconds=3)
        req = ChatRequest(model="qwen3.5:4b", messages=[ChatMessage(role="user",content="test")], think=False)
        self.assertIs(provider._build_chat_body(req,stream=False)["think"],False)
        self.assertNotIn("think",provider._build_chat_body(req.model_copy(update={"think":None}),stream=False))

    def test_safe_checkpoint_cannot_replay_unknown_write(self):
        step = N(id=8, plan_id=3, task_id=1, status="failed", tool_name="desktop.launch_named_app",
                 observation_status="failed_permanent",step_index=0)
        task = N(id=1, cancel_requested=False)
        checkpoint = N(task_id=1,plan_revision=2,next_step_index=None,state_json={"needs_replan":True,
             "precondition_failure":{"step_id":8,"plan_id":3,"plan_revision":2,"tool_id":step.tool_name,"code":"app_name_unresolved"}})
        decision = decide_resume(task=task, checkpoint=checkpoint,last_step=step,has_plan=True)
        self.assertEqual(decision.action,ResumeAction.RESUME_FROM_STEP)
        self.assertIsNone(decision.next_step_index)
        checkpoint.state_json["precondition_failure"]["code"] = "timeout"
        self.assertEqual(decide_resume(task=task,checkpoint=checkpoint,last_step=step,has_plan=True).action,ResumeAction.INTERRUPT)
        self.assertEqual(decide_resume(task=task,checkpoint=None,last_step=step,has_plan=True).action,ResumeAction.INTERRUPT)


class PipelineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(data_dir=Path(self.tmp.name),enable_desktop_automation=True)
        self.engine = create_engine(self.settings)
        async with self.engine.begin() as c:
            await c.run_sync(Base.metadata.create_all)
        self.sf = create_session_factory(self.engine)

    async def asyncTearDown(self):
        await self.engine.dispose()
        self.tmp.cleanup()

    async def create(self, instruction):
        async with self.sf() as s:
            task = Task(public_id=uuid.uuid4().hex,instruction=instruction,status="queued",max_seconds=60,max_iterations=12)
            s.add(task)
            await s.commit()
            return task.id

    async def read(self, tid):
        async with self.sf() as s:
            return await s.get(Task,tid), list((await s.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid).order_by(ExecutionStep.step_index))).all())

    def orchestrator(self, registry, manager, desktop):
        return AgentOrchestrator(session_factory=self.sf,settings=self.settings,registry=registry, manager=manager,event_bus=EventBus(),desktop_manager=desktop)

    async def test_switch_without_ollama(self):
        w = win()
        mgr = N(list_windows=AsyncMock(return_value=[w]),get_window=AsyncMock(return_value=w),
            get_active_window=AsyncMock(side_effect=[win(10,"Other","other.exe"),w]),activate_window=AsyncMock())
        model = N(list_models=AsyncMock(side_effect=AssertionError("model not needed")),chat=AsyncMock(side_effect=AssertionError("model not needed")))
        registry = ToolRegistry()
        registry.register(SwitchNamedWindowTool)
        tid = await self.create("Switch to Antigravity app.")
        await self.orchestrator(registry,model,mgr).run(tid)
        task,steps = await self.read(tid)
        self.assertEqual(task.status,"completed",task.result_summary)
        self.assertEqual(steps[0].output_json["window"]["title"],w.title)
        self.assertEqual(steps[0].verification_status,"verified")
        mgr.activate_window.assert_awaited_once_with(w.handle)
        model.chat.assert_not_awaited()

    async def test_ambiguous_switch_no_action(self):
        registry = ToolRegistry()
        registry.register(SwitchNamedWindowTool)
        mgr = N(list_windows=AsyncMock(return_value=[win(),win(23)]),activate_window=AsyncMock())
        context = ToolContext(settings=self.settings,session_factory=self.sf,registry=registry,services=ToolServices(desktop_manager=mgr))
        with self.assertRaisesRegex(ToolPermanentError,"Several windows"):
            await SwitchNamedWindowTool().execute(SwitchNamedWindowTool.input_schema(name="Antigravity"),context)
        mgr.activate_window.assert_not_awaited()

    async def test_read_without_ollama(self):
        w = win()
        mgr = N(get_active_window=AsyncMock(return_value=w),read_visible_window_text=AsyncMock(return_value=("Actual page text",False)))
        registry = ToolRegistry()
        registry.register(ReadWindowTextTool)
        model = N(list_models=AsyncMock(side_effect=AssertionError("model not needed")),chat=AsyncMock(side_effect=AssertionError("model not needed")))
        tid = await self.create("Read the text displayed in the active window.")
        with patch("app.tools.desktop.named.check_uia_available",return_value=(True,None)):
            await self.orchestrator(registry,model,mgr).run(tid)
        task,steps = await self.read(tid)
        self.assertEqual(task.status,"completed",task.result_summary)
        self.assertEqual(steps[0].output_json["text"],"Actual page text")
        self.assertEqual(steps[0].verification_status,"verified")
        model.chat.assert_not_awaited()

    async def test_foreground_change_does_not_report_text(self):
        registry = ToolRegistry()
        registry.register(ReadWindowTextTool)
        mgr = N(get_active_window=AsyncMock(side_effect=[win(),win(44,"Other","other.exe")]),
                read_visible_window_text=AsyncMock(return_value=("Unverified text",False)))
        context = ToolContext(settings=self.settings,session_factory=self.sf,registry=registry,services=ToolServices(desktop_manager=mgr))
        with self.assertRaisesRegex(ToolPermanentError,"Foreground window changed"):
            await ReadWindowTextTool().execute(ReadWindowTextTool.input_schema(),context)

    async def test_activation_not_verified(self):
        registry = ToolRegistry()
        registry.register(SwitchNamedWindowTool)
        w, other = win(), win(44,"Other","other.exe")
        mgr = N(list_windows=AsyncMock(return_value=[w]),get_window=AsyncMock(return_value=w),
                get_active_window=AsyncMock(return_value=other),activate_window=AsyncMock())
        context = ToolContext(settings=self.settings,session_factory=self.sf,registry=registry,services=ToolServices(desktop_manager=mgr))
        with self.assertRaisesRegex(ToolPermanentError,"did not confirm"):
            await SwitchNamedWindowTool().execute(SwitchNamedWindowTool.input_schema(name="Antigravity"),context)

    async def test_no_accessible_text_not_success(self):
        registry = ToolRegistry()
        registry.register(ReadWindowTextTool)
        mgr = N(get_active_window=AsyncMock(return_value=win()),read_visible_window_text=AsyncMock(return_value=("",True)))
        context = ToolContext(settings=self.settings,session_factory=self.sf,registry=registry,services=ToolServices(desktop_manager=mgr))
        with self.assertRaisesRegex(ToolPermanentError,"No accessible text"):
            await ReadWindowTextTool().execute(ReadWindowTextTool.input_schema(),context)

    async def test_launch_lookup_replans_and_discovers(self):
        registry = ToolRegistry()
        registry.register(LaunchNamedAppTool)
        registry.register(ListInstalledAppsTool)
        app = N(app_id="app-1", display_name="Example Editor 2026",source=N(value="start_menu"),executable_path=None,publisher=None,version=None)
        desktop = N(list_installed_apps=AsyncMock(return_value=[app]),launch_installed=AsyncMock(),
                    discovery=N(last_refresh_at=lambda:1))
        manager = LLMManager(self.settings)
        await manager.start()
        manager._last_models["ollama"] = [ModelMetadata(provider_id="ollama",name="qwen3.5:4b",capabilities=ModelCapabilities(text_generation=True))]
        requests = []
        def respond(req):
            payload = json.loads(req.content)
            requests.append(payload)
            decision = {"action":"tool","tool":"desktop.launch_named_app","args":{"name":"Example Editor"},"message":"Launch editor"} if len(requests)==1 else {"action":"ask","message":"Did you mean Example Editor 2026?"}
            return httpx.Response(200,json={"model":"qwen3.5:4b","message":{"role":"assistant","content":json.dumps(decision)},"done":True})
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(respond),trust_env=False) as client:
                manager._providers["ollama"] = OllamaProvider(base_url="http://127.0.0.1:11434",client=client,timeout_seconds=3)
                tid = await self.create("Open Example Editor and inspect its toolbar")
                orchestrator = self.orchestrator(registry,manager,desktop)
                await orchestrator.run(tid)
                task,steps = await self.read(tid)
                self.assertEqual(task.status,"queued",task.result_summary)
                self.assertEqual(steps[0].status,"failed")
                await orchestrator.run(tid)
                task,steps = await self.read(tid)
                self.assertEqual(task.status,"queued",task.result_summary)
                self.assertEqual(steps[1].tool_name,"desktop.list_installed_apps")
                self.assertEqual(steps[1].output_json["items"][0]["app_id"],"app-1")
                self.assertEqual(len(requests),1,"Discovery must happen before another model request")
                await orchestrator.run(tid)
                self.assertTrue(any("Example Editor 2026" in m["content"] for m in requests[-1]["messages"]))
                self.assertTrue(all(r["think"] is False for r in requests))
                desktop.launch_installed.assert_not_awaited()
        finally:
            await manager.stop()
