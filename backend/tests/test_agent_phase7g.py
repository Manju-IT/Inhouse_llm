"""Regression coverage for generic action loop and DB contention fixes."""
import asyncio
import json
import uuid
from types import SimpleNamespace as N
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select, text
from pydantic import BaseModel

from app.agent.adaptive import validate_grounding
from app.agent.events import EventBus
from app.agent.orchestrator import AgentOrchestrator
from app.agent.task_recovery import recover_orphaned_tasks, record_terminal_failure
from app.config import Settings
from app.database.base import Base
from app.database.enums import ExtractionStatus, RiskLevel
from app.database.models import Task, TaskEvent, ExecutionStep, SearchRoot, AgentPlan
from app.database.session import create_engine, create_session_factory
from app.documents.types import ExtractionResult, ExtractedSection
from app.indexing.indexer import Indexer
from app.llm.manager import LLMManager
from app.llm.ollama import OllamaProvider
from app.llm.contracts import ModelMetadata, ModelCapabilities
from app.tools.base import Tool, SideEffectKind
from app.tools.registry import ToolRegistry
from app.tools.desktop.compound import CompoundDesktopTool
from app.tools.executor import invoke_tool
from app.tools.base import ToolContext
import app.tools.desktop.compound as compound


async def database(tmp_path):
    settings = Settings(data_dir=tmp_path, enable_desktop_automation=True)
    engine = create_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return settings, engine, create_session_factory(engine)


async def create_task(sf, instruction="Open Paint and inspect its toolbar", status="queued"):
    async with sf() as s:
        task = Task(public_id=uuid.uuid4().hex, instruction=instruction, status=status,
                    max_seconds=60, max_iterations=12)
        s.add(task)
        await s.commit()
        return task.id


@pytest.mark.asyncio
async def test_index_does_not_hold_database_write_lock_during_extraction(tmp_path):
    settings, engine, sf = await database(tmp_path)
    doc = tmp_path / "probe.txt"
    doc.write_text("example document", encoding="utf8")
    async with sf() as s:
        root = SearchRoot(path=str(tmp_path))
        s.add(root)
        await s.commit()
        root_id = root.id
    tid = await create_task(sf, status="running")
    entered = asyncio.Event()
    release = asyncio.Event()
    indexer = Indexer(session_factory=sf, settings=settings, extractor_registry=None)
    async def extract(*args):
        entered.set()
        await release.wait()
        return ExtractionResult(status=ExtractionStatus.SUCCESS, document_kind="text",
            sections=[ExtractedSection("example document")])
    indexer._extract = extract
    job = asyncio.create_task(indexer.run_paths({root_id: [str(doc)]}))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        # Previously this write waited on the extraction's write lock.
        await asyncio.wait_for(record_terminal_failure(sf, tid, "Model timed out."), 2)
        async with sf() as s:
            assert (await s.get(Task, tid)).status == "failed"
        release.set()
        outcome = await asyncio.wait_for(job, 5)
        assert outcome.error is None, outcome.error
    finally:
        release.set()
        await job
        await engine.dispose()


@pytest.mark.asyncio
async def test_recover_stale_task_and_step_atomic(tmp_path):
    _, engine, sf = await database(tmp_path)
    tid = await create_task(sf, status="running")
    async with sf() as s:
        s.add(ExecutionStep(task_id=tid, step_index=0, kind="tool_call", status="running", tool_name="desktop.invoke_control"))
        await s.commit()
    try:
        assert await recover_orphaned_tasks(sf) == 1
        assert await recover_orphaned_tasks(sf) == 0
        async with sf() as s:
            assert (await s.get(Task, tid)).status == "interrupted"
            step = (await s.scalars(select(ExecutionStep))).one()
            assert step.status == "failed"
            event = (await s.scalars(select(TaskEvent))).one()
            assert event.kind == "task.failed"
    finally:
        await engine.dispose()


class Empty(BaseModel):
    pass

class Target(BaseModel):
    window_handle: int

class LaunchInput(BaseModel):
    name: str

class WindowOutput(BaseModel):
    items: list[dict]

class ObserveOutput(BaseModel):
    observation: dict

class LaunchOutput(BaseModel):
    launched: bool

class MockLaunch(Tool):
    id = "desktop.launch_named_app"
    name = "Launch app"
    description = "Launch app"
    category = "desktop"
    risk = RiskLevel.LOCAL_REVERSIBLE
    side_effects = SideEffectKind.LOCAL_WRITE
    retry_safe = False
    input_schema = LaunchInput
    output_schema = LaunchOutput
    async def execute(self, arguments, context):
        assert arguments.name == "Paint"
        return LaunchOutput(launched=True)

class MockWindows(Tool):
    id = "desktop.list_windows"
    name = "List windows"
    description = "List windows"
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    input_schema = Empty
    output_schema = WindowOutput
    async def execute(self, arguments, context):
        return WindowOutput(items=[{"handle": 735, "title": "Paint", "is_protected": False}])

class MockObserve(Tool):
    id = "desktop.observe_window"
    name = "Observe controls"
    description = "Observe controls"
    category = "desktop"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.READ
    input_schema = Target
    output_schema = ObserveOutput
    async def execute(self, arguments, context):
        assert arguments.window_handle == 735
        return ObserveOutput(observation={"window_handle": 735, "observation_id":"live-paint",
            "controls":[{"index": 3, "role":"button", "name":"Brushes", "enabled":True, "visible":True}]})

@pytest.mark.asyncio
async def test_adaptive_model_sees_runtime_window_id_and_control(tmp_path):
    settings, engine, sf = await database(tmp_path)
    tid = await create_task(sf)
    registry = ToolRegistry()
    for tool in (MockLaunch, MockWindows, MockObserve):
        registry.register(tool)
    manager = LLMManager(settings)
    await manager.start()
    manager._last_models["ollama"] = [ModelMetadata(provider_id="ollama", name="qwen:7b",
        capabilities=ModelCapabilities(text_generation=True))]
    decisions = [
        {"action":"tool", "tool":"desktop.launch_named_app","args":{"name":"Paint"},"message":"Launch Paint"},
        {"action":"tool", "tool":"desktop.list_windows","args":{},"message":"Locate Paint"},
        {"action":"tool", "tool":"desktop.observe_window","args":{"window_handle":735},"message":"Inspect toolbar"},
        {"action":"done","message":"Paint toolbar contains Brushes."},
    ]
    prompts = []
    def respond(req):
        req_json = json.loads(req.content)
        prompts.append(req_json["messages"][-1]["content"])
        return httpx.Response(200, json={"model":"qwen:7b","message":{"role":"assistant",
            "content":json.dumps(decisions[len(prompts)-1])},"done":True})
    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
            manager._providers["ollama"] = OllamaProvider(base_url="http://127.0.0.1:11434", client=client, timeout_seconds=3)
            orchestrator = AgentOrchestrator(session_factory=sf, settings=settings, registry=registry,
                manager=manager, event_bus=EventBus())
            for _ in range(5):
                await orchestrator.run(tid)
                async with sf() as s:
                    task = await s.get(Task,tid)
                    if task.status != "queued":
                        break
            assert task.status == "partially_completed", task.result_summary
            assert "Brushes" in task.result_summary
            assert "735" in prompts[2]
            assert "live-paint" in prompts[3] and "Brushes" in prompts[3]
            async with sf() as s:
                steps = list((await s.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid))).all())
                assert len(steps) == 3
                assert len(list((await s.scalars(select(AgentPlan))).all())) == 4
    finally:
        await manager.stop()
        await engine.dispose()


def test_reject_invented_control():
    history = [{"tool":"desktop.observe_window","args":{},"status":"succeeded","error":None,"index":1,
        "output":{"observation":{"window_handle":735,"observation_id":"real","controls":[{"index":3}]}}}]
    with pytest.raises(ValueError, match="latest"):
        validate_grounding("desktop.invoke_control", {"window_handle":735,"observation_id":"fake","control_index":3}, history)
    with pytest.raises(ValueError, match="not returned"):
        validate_grounding("desktop.invoke_control", {"window_handle":735,"observation_id":"real","control_index":99}, history)
    validate_grounding("desktop.invoke_control", {"window_handle":735,"observation_id":"real","control_index":3}, history)


@pytest.mark.asyncio
async def test_calculator_accessible_buttons_without_foreground(tmp_path, monkeypatch):
    from test_agent_phase7f import run_task, CALC
    monkeypatch.setattr(compound, "check_uia_available", lambda _: (True, None))
    window = N(handle=456, is_visible=True, is_protected=False, process_name="CalculatorApp.exe", is_active=False)
    names = ["clearButton", "num1Button", "num2Button", "num5Button", "multiplyButton", "num4Button", "equalButton"]
    ctrls = [N(automation_id=n, name=n, index=i, visible=True, enabled=True, supported_patterns=("invoke",)) for i,n in enumerate(names)]
    obs = N(window_handle=456, process_name="CalculatorApp.exe", observation_id="obs",
        controls=ctrls+[N(automation_id="CalculatorResults", name="Display is 3,000")])
    # Display in the mock is read only after the last action; verifies no activate call.
    mgr = N(list_windows=AsyncMock(side_effect=[[], [window]]), launch_builtin=AsyncMock(),
        observe_window=AsyncMock(return_value=obs), invoke_control=AsyncMock(return_value=N(ok=True, observation=obs)),
        activate_window=AsyncMock(side_effect=AssertionError("foreground must not be requested")))
    task,_,steps = await run_task(tmp_path, CALC, desktop=mgr)
    assert task.status == "completed", task.result_summary
    assert steps[0].output_json["verified"]
    mgr.activate_window.assert_not_awaited()
    assert mgr.invoke_control.await_count == 8

@pytest.mark.asyncio
async def test_reported_native_failure_is_not_success(tmp_path):
    class Result(BaseModel):
        result: dict
    class NativeFailure(Tool):
        id = "desktop.invoke_control"
        name = "Invoke"
        description = "Invoke"
        category = "desktop"
        risk = RiskLevel.LOCAL_REVERSIBLE
        side_effects = SideEffectKind.LOCAL_WRITE
        retry_safe = False
        input_schema = Empty
        output_schema = Result
        async def execute(self, arguments, context):
            return Result(result={"ok":False, "error_code":"stale_control","message":"Control changed."})
    registry = ToolRegistry()
    registry.register(NativeFailure)
    result = await invoke_tool(tool_cls=NativeFailure, raw_arguments={},
                              context=ToolContext(settings=Settings(data_dir=tmp_path), registry=registry, session_factory=None))
    assert result.status.value == "failed_permanent"
    assert result.error_code == "stale_control"


@pytest.mark.asyncio
async def test_cancel_slow_model_without_waiting_for_model_timeout(tmp_path):
    settings, engine, sf = await database(tmp_path)
    tid = await create_task(sf)
    manager = LLMManager(settings)
    await manager.start()
    manager._last_models["ollama"] = [ModelMetadata(provider_id="ollama",name="qwen:7b",
        capabilities=ModelCapabilities(text_generation=True))]
    entered = asyncio.Event()
    async def hang(*args, **kwargs):
        entered.set()
        await asyncio.sleep(120)
    manager.chat = hang
    registry = ToolRegistry()
    registry.register(MockLaunch)
    orchestrator = AgentOrchestrator(session_factory=sf, settings=settings, registry=registry, manager=manager, event_bus=EventBus())
    running = asyncio.create_task(orchestrator.run(tid))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        async with sf() as s:
            task = await s.get(Task, tid)
            task.cancel_requested = True
            await s.commit()
        await asyncio.wait_for(running, 4)
        async with sf() as s:
            assert (await s.get(Task,tid)).status == "cancelled"
    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)
        await manager.stop()
        await engine.dispose()
