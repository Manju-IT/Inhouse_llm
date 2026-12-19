"""Regression tests: real SQLite, orchestrator, executor and HTTP provider; Windows mocked."""
import asyncio
import uuid
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select

from app.agent.events import EventBus
from app.agent.intent_router import desktop_plan
from app.agent.orchestrator import AgentOrchestrator
from app.config import Settings
from app.database.base import Base
from app.database.enums import DesktopControlRole, ObservationStatus
from app.database.models import Task, TaskEvent, ExecutionStep
from app.database.session import create_engine, create_session_factory
from app.llm.manager import LLMManager
from app.llm.ollama import OllamaProvider
from app.llm.contracts import ModelMetadata, ModelCapabilities, ChatRequest, ChatMessage
from app.llm.errors import ProviderTimeoutError
from app.tools.base import ToolContext, ToolServices
from app.tools.desktop.compound import CompoundDesktopTool
from app.tools.executor import invoke_tool
from app.tools.registry import ToolRegistry
import app.tools.desktop.compound as compound

NOTEPAD = 'Open Notepad and type "Hello World"'
CALC = "Open Calculator and calculate 125 multiplied by 24."

@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setattr(compound, "check_uia_available", lambda _: (True, None))
    window = N(handle=123, is_visible=True, is_protected=False, process_name="notepad.exe", is_active=True)
    editor = N(role=DesktopControlRole.EDIT, visible=True, enabled=True, index=1, supported_patterns=("text",))
    obs = N(controls=[editor], observation_id="obs")
    return N(list_windows=AsyncMock(side_effect=[[], [window]]), launch_builtin=AsyncMock(return_value=(1, "notepad.exe")),
             list_installed_apps=AsyncMock(side_effect=AssertionError("full app scan should not occur")),
             activate_window=AsyncMock(), get_active_window=AsyncMock(return_value=window),
             observe_window=AsyncMock(return_value=obs), fill_blank_notepad_editor=AsyncMock(return_value=True))

async def run_task(tmp_path, instruction, *, desktop=None, model=None, enabled=True, register=True, max_seconds=20):
    settings = Settings(data_dir=tmp_path, enable_desktop_automation=enabled)
    engine = create_engine(settings)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sf = create_session_factory(engine)
        async with sf() as s:
            task = Task(public_id=uuid.uuid4().hex, instruction=instruction, status="queued", max_seconds=max_seconds)
            s.add(task)
            await s.commit()
            tid = task.id
        registry = ToolRegistry()
        if register:
            registry.register(CompoundDesktopTool)
        if model is None:
            model = N(list_models=AsyncMock(side_effect=AssertionError("unexpected model discovery")),
                      chat=AsyncMock(side_effect=AssertionError("unexpected model chat")))
        await AgentOrchestrator(session_factory=sf, settings=settings, registry=registry, manager=model,
            event_bus=EventBus(), desktop_manager=desktop).run(tid)
        async with sf() as s:
            task = await s.get(Task, tid)
            events = (await s.scalars(select(TaskEvent).order_by(TaskEvent.seq))).all()
            steps = (await s.scalars(select(ExecutionStep))).all()
            return task, events, steps
    finally:
        await engine.dispose()

def phases(events):
    return [e.payload["stage"] for e in events if e.kind == "execution.phase"]

@pytest.mark.parametrize("text", [NOTEPAD, NOTEPAD + ".", "Please open Notepad and type “Hello World”.", CALC])
def test_router(text):
    assert desktop_plan(text).steps[0].tool_id == "desktop.compound_action"

@pytest.mark.asyncio
async def test_notepad_direct_success(tmp_path, desktop):
    task, events, steps = await run_task(tmp_path, NOTEPAD, desktop=desktop)
    assert task.status == "completed", task.result_summary
    assert task.result_summary == "Text entered and read back."
    assert "direct_route" in phases(events) and "model_request" not in phases(events)
    assert "desktop_type_verify" in phases(events)
    assert len(steps) == 1 and steps[0].verification_status == "verified"
    desktop.launch_builtin.assert_awaited_once_with("Notepad")
    desktop.fill_blank_notepad_editor.assert_awaited_once_with(123, "obs", 1, "Hello World")
    desktop.list_installed_apps.assert_not_awaited()

@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,register,reason", [(False, True, "disabled"), (True, False, "not registered"), (True, True, "did not initialize")])
async def test_unavailable_never_falls_back(tmp_path, enabled, register, reason):
    task, events, steps = await run_task(tmp_path, NOTEPAD, enabled=enabled, register=register)
    assert task.status == "failed"
    assert reason in task.error
    assert not steps
    assert "direct_preflight" in phases(events) and "model_request" not in phases(events)

@pytest.mark.asyncio
async def test_launch_timeout_is_named(tmp_path, desktop):
    desktop.launch_builtin.side_effect = lambda *a: None
    async def hang(*a):
        await asyncio.sleep(1000)
    desktop.launch_builtin.side_effect = hang
    task, events, steps = await run_task(tmp_path, NOTEPAD, desktop=desktop)
    assert task.status == "failed"
    assert "Timed out after 5s" in task.error
    assert "desktop_launch" in phases(events)
    assert len(steps) == 1
    desktop.fill_blank_notepad_editor.assert_not_awaited()

@pytest.mark.asyncio
async def test_unverified_not_completed(tmp_path, desktop):
    desktop.fill_blank_notepad_editor.return_value = False
    task, events, steps = await run_task(tmp_path, NOTEPAD, desktop=desktop)
    assert task.status == "partially_completed", task.result_summary
    assert steps[0].verification_status == "unverified"

@pytest.mark.asyncio
async def test_calculator(tmp_path, desktop):
    window = N(handle=456, is_visible=True, is_protected=False, process_name="CalculatorApp.exe", is_active=True)
    desktop.list_windows.side_effect = [[], [window]]
    desktop.get_active_window.return_value = window
    display = N(automation_id="CalculatorResults", name="Display is 3,000")
    desktop.observe_window.return_value = N(window_handle=456, process_name="CalculatorApp.exe", controls=[])
    desktop.send_keys = AsyncMock(return_value=N(ok=True, observation=N(controls=[display])))
    task, events, steps = await run_task(tmp_path, CALC, desktop=desktop)
    assert task.status == "completed", task.result_summary
    assert "3000" in task.result_summary
    assert steps[0].output_json["verified"] is True
    desktop.send_keys.assert_awaited_once_with(456,"{ESC}125*24{ENTER}")

@pytest.mark.asyncio
async def test_real_ollama_http_adapter_error_and_progress(tmp_path):
    settings = Settings(data_dir=tmp_path)
    manager = LLMManager(settings)
    await manager.start()
    seen = []
    def respond(req):
        seen.append(req.url.path)
        if req.url.path == "/api/chat":
            return httpx.Response(500, json={"error": "model runner connection forcibly closed"})
        raise AssertionError(str(req.url))
    manager._last_models["ollama"] = [ModelMetadata(provider_id="ollama",name="qwen:7b",capabilities=ModelCapabilities(text_generation=True))]
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
        manager._providers["ollama"] = OllamaProvider(base_url="http://127.0.0.1:11434",client=client,timeout_seconds=1)
        try:
            task, events, steps = await run_task(tmp_path, "Summarize my plans for the week", model=manager)
            assert task.status == "failed", task.result_summary
            assert "runner failed" in task.error
            assert seen == ["/api/chat"]
            assert "model_queue" in phases(events) and "model_request" in phases(events)
            assert "model_response" not in phases(events)
            assert not steps
        finally:
            await manager.stop()

@pytest.mark.asyncio
async def test_model_queue_timeout_no_http(tmp_path):
    manager = LLMManager(Settings(data_dir=tmp_path))
    await manager.start()
    provider = manager.provider()
    provider.chat = AsyncMock()
    stages=[]
    async def progress(s,m): stages.append(s)
    req=ChatRequest(model="qwen:7b",messages=[ChatMessage(role="user",content="test")])
    try:
        async with manager._semaphores["ollama"].acquire():
            with pytest.raises(ProviderTimeoutError, match="no chat request was sent"):
                await manager.chat(req, queue_timeout=.01, progress=progress)
        assert stages == ["model_queue"]
        provider.chat.assert_not_awaited()
        assert manager._semaphores["ollama"].active == 0
    finally:
        await manager.stop()

@pytest.mark.asyncio
async def test_task_timeout_records_stage(tmp_path, desktop):
    async def stuck(*args):
        await asyncio.sleep(1000)
    desktop.fill_blank_notepad_editor.side_effect = stuck
    # launch and selection complete immediately; outer budget expires while typing.
    task, events, steps = await run_task(tmp_path, NOTEPAD, desktop=desktop, max_seconds=1)
    assert task.status == "failed"
    assert "desktop_type_verify" in task.error
    assert steps[0].status == "failed"

def test_actual_api_worker_and_sse(tmp_path, monkeypatch, desktop):
    """Submit via real API, execute through the real queue worker and replay SSE."""
    import time
    from fastapi.testclient import TestClient
    from app.config import get_settings
    from app.main import create_app
    from app.desktop.manager import DesktopManager
    monkeypatch.setenv("PERSONALOS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PERSONALOS_ENABLE_DESKTOP_AUTOMATION", "true")
    monkeypatch.setenv("PERSONALOS_INDEXING_ENABLED", "false")
    monkeypatch.setenv("PERSONALOS_WATCH_ENABLED", "false")
    monkeypatch.setenv("PERSONALOS_APPROVED_ROOTS", "[]")
    monkeypatch.setenv("PERSONALOS_TASK_QUEUE_POLL_SECONDS", "0.1")
    get_settings.cache_clear()
    for name in ("list_windows", "launch_builtin", "activate_window", "get_active_window", "observe_window", "fill_blank_notepad_editor"):
        monkeypatch.setattr(DesktopManager, name, getattr(desktop, name))
    unreachable = AsyncMock(side_effect=AssertionError("must not invoke Ollama"))
    monkeypatch.setattr(LLMManager, "chat", unreachable)
    try:
        with TestClient(create_app()) as client:
            health = client.get("/api/v1/health").json()
            assert health["agent_build"] == "phase8D-manual-20261218"
            assert health["desktop_manager_initialized"]
            token = client.get("/api/v1/session").json()["token"]
            tools = client.get("/api/v1/agent/tools/desktop.compound_action")
            assert tools.status_code == 200, tools.text
            create = client.post("/api/v1/tasks", json={"instruction": NOTEPAD},
                headers={"X-PersonalOS-Token": token})
            assert create.status_code == 201, create.text
            path = "/api/v1/tasks/" + create.json()["public_id"]
            for _ in range(100):
                task = client.get(path).json()
                if task["status"] in ("completed", "failed", "partially_completed"):
                    break
                time.sleep(.05)
            assert task["status"] == "completed", task
            events = client.get(path+"/events").json()["items"]
            assert any(e["kind"] == "execution.phase" and e["payload"]["stage"] == "direct_route" for e in events)
            assert client.get(path+"/steps").json()["items"][0]["verification_status"] == "verified"
            stream = client.get(path+"/events/stream")
            assert "event: execution.phase" in stream.text and "event: task.completed" in stream.text
            unreachable.assert_not_awaited()
    finally:
        get_settings.cache_clear()

@pytest.mark.asyncio
async def test_metadata_not_blocked_by_inference(tmp_path):
    manager = LLMManager(Settings(data_dir=tmp_path))
    await manager.start()
    manager.provider().list_models = AsyncMock(return_value=[])
    try:
        async with manager._semaphores["ollama"].acquire():
            assert await asyncio.wait_for(manager.list_models(), .2) == []
    finally:
        await manager.stop()

def test_strict_editor_does_not_treat_read_error_as_blank():
    from app.desktop.interaction import _strict_editor_text
    from app.desktop.errors import DesktopActionError
    with pytest.raises(DesktopActionError, match="actual editor contents"):
        _strict_editor_text(N(window_text=lambda: ""))
    assert _strict_editor_text(N(iface_value=N(CurrentValue="existing text"))) == "existing text"

@pytest.mark.asyncio
async def test_model_success_is_not_removed(tmp_path):
    manager = LLMManager(Settings(data_dir=tmp_path))
    await manager.start()
    manager._last_models["ollama"] = [ModelMetadata(provider_id="ollama",name="qwen:7b",capabilities=ModelCapabilities(text_generation=True))]
    calls = []
    def respond(req):
        import json
        data = json.loads(req.content)
        calls.append(data)
        return httpx.Response(200, json={"model":"qwen:7b", "message":{"role":"assistant","content":json.dumps({"rationale":"A safe model response.","steps":[],"missing_information":[]})},"done":True})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
        manager._providers["ollama"] = OllamaProvider(base_url="http://127.0.0.1:11434",client=client,timeout_seconds=1)
        try:
            task, events, _ = await run_task(tmp_path, "Explain the purpose of this application", model=manager)
            assert task.status == "completed", task.result_summary
            assert len(calls) == 1 and calls[0]["model"] == "qwen:7b" and calls[0]["format"] == "json"
            assert "model_response" in phases(events)
        finally:
            await manager.stop()
