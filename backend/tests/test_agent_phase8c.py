"""Phase 8C: content-region OCR, overlay redaction and approval-bound UIA."""
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace as N
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch
from dataclasses import replace
import tempfile
import uuid
from pathlib import Path

from sqlalchemy import select
from app.config import Settings
from app.desktop.action_selection import ActionRequest, choose_control, prepare_action_sync, execute_action_sync
from app.desktop.contracts import ControlInfo
from app.desktop.content_region import choose_content_region
from app.desktop.screenshot import redact_overlays, covered_area
from app.desktop.errors import DesktopActionError
from app.database.enums import DesktopControlRole
from app.agent.intent_router import desktop_plan
from app.agent.adaptive import validate_grounding
from app.agent.orchestrator import AgentOrchestrator
from app.agent.events import EventBus
from app.api.v1.approvals import decide_approval
from app.schemas.approvals import ApprovalDecisionRequest
from app.database.base import Base
from app.database.models import Task, ExecutionStep, Approval
from app.database.session import create_engine, create_session_factory
from app.tools.registry import ToolRegistry
from app.tools.desktop.named import OpenNamedWindowTool
from app.tools.desktop.semantic import PrepareActionTool, ExecutePreparedActionTool
from test_agent_phase7h import win
import test_agent_phase8b as phase8b


def control(name="Search", role=DesktopControlRole.BUTTON, patterns=("invoke",), index=0):
    return ControlInfo(index,role,name,"example-id","ExampleControl",True,True,(10,20,40,60),patterns)


class OverlayTests(phase8b.CaptureTests):
    def test_small_overlay_masked_and_metadata(self):
        native, png = self.mock_mss()
        native.grab.return_value=N(rgb=b"\x00"*(1000*320*3),size=(1000,320))
        self.mocks["visible_windows_above"].return_value=[(99,(20,30,30,50))]
        captured=self.service.capture_for_ocr(self.w.handle,expected_pid=self.w.process_id,
            expected_title=self.w.title,max_pixels=400000)
        self.assertGreater(captured.occluded_fraction,0)
        self.assertLess(captured.occluded_fraction,.35)
        self.assertEqual(png.to_png.call_args.args[0][:3],b"\xff"*3)
        self.service.verify_ocr_capture(self.w.handle,self.w.process_id,self.w.title,captured)
        self.mocks["visible_windows_above"].return_value=[]
        with self.assertRaisesRegex(DesktopActionError,"moved during recognition"):
            self.service.verify_ocr_capture(self.w.handle,self.w.process_id,self.w.title,captured)

    def test_large_or_unknown_overlay_rejected(self):
        native,_=self.mock_mss()
        for above in (None,[(99,(20,30,1000,350))]):
            self.mocks["visible_windows_above"].return_value=above
            with self.assertRaises(DesktopActionError):
                self.service.capture_for_ocr(self.w.handle,expected_pid=self.w.process_id,
                    expected_title=self.w.title,max_pixels=400000)
        native.grab.assert_not_called()

class SelectionTests(TestCase):
    def test_mask_and_overlap_union(self):
        self.assertEqual(covered_area(((0,0,2,2),(1,0,3,2))),6)
        self.assertEqual(redact_overlays(b"\x00"*12,(0,0,2,2),((1,0,2,1),)),b"\x00"*3+b"\xff"*3+b"\x00"*6)

    def test_choose_document_region(self):
        window=(0,0,1000,600); doc=(20,100,980,550)
        self.assertEqual(choose_content_region(window,[doc,(22,110,900,500),(0,0,50,50)]),doc)
        self.assertIsNone(choose_content_region(window,[(0,100,490,550),(510,100,1000,550)]))

    def test_exact_match_no_guess(self):
        req=ActionRequest(action="click",label="search")
        self.assertEqual(choose_control(req,[control()])[1],"invoke")
        with self.assertRaisesRegex(DesktopActionError,"exactly matches"):
            choose_control(req,[control("Search the web")])
        with self.assertRaisesRegex(DesktopActionError,"2 controls"):
            choose_control(req,[control(),control(index=1)])
        with self.assertRaisesRegex(DesktopActionError,"no supported"):
            choose_control(req,[control(patterns=())])

    def test_router_preserves_payload_and_requires_complete_grammar(self):
        plan=desktop_plan('Open Example Editor and set "Title" to "Keep My Case"')
        self.assertEqual(plan.steps[1].tool_input,{"action":"set_text","label":"Title","text":"Keep My Case"})
        self.assertEqual(plan.steps[2].tool_input,{"proposal_id":"$prepared_action"})
        self.assertIsNone(desktop_plan('Open Example Editor and click "File" then delete all'))
        self.assertEqual(desktop_plan('Click "File" in the active window').steps[0].tool_id,"desktop.prepare_action")
        self.assertEqual(desktop_plan("Open Calculator and list controls").steps[1].tool_id,"desktop.inspect_controls")

    def test_grounding_rejects_model_proposal_and_guessed_id(self):
        history=[{"tool":"desktop.prepare_action","status":"succeeded","output":{"proposal_id":"a"*32},"args":{}}]
        validate_grounding("desktop.execute_prepared_action",{"proposal_id":"a"*32},history)
        for args in ({"proposal_id":"b"*32},{"proposal_id":"a"*32,"proposal":{}}):
            with self.assertRaises(ValueError):
                validate_grounding("desktop.execute_prepared_action",args,history)

    def test_preview_no_mutation_recheck_and_invoke(self):
        target=win(22,"Test app","test.exe")
        wrapper=Mock()
        native=wrapper.element_info.element
        native.GetRuntimeId.return_value=[1,2,3]
        native.CurrentIsPassword=False; native.CurrentIsOffscreen=False; native.CurrentIsEnabled=True
        with patch("app.desktop.action_selection.assert_target"), patch("app.desktop.action_selection.assert_action_live"), patch("app.desktop.action_selection.scan_candidates",return_value=[(control(),wrapper)]):
            p=prepare_action_sync(Settings(),target,ActionRequest(action="click",label="Search"))
            wrapper.iface_invoke.Invoke.assert_not_called()
            native.GetRuntimeId.return_value=[1,2,4]
            with self.assertRaisesRegex(DesktopActionError,"instance changed"):
                execute_action_sync(Settings(),p)
            wrapper.iface_invoke.Invoke.assert_not_called()
            native.GetRuntimeId.return_value=[1,2,3]
            verified,_=execute_action_sync(Settings(),p)
            self.assertFalse(verified)
            wrapper.iface_invoke.Invoke.assert_called_once()
            with self.assertRaisesRegex(DesktopActionError,"expired"):
                execute_action_sync(Settings(),p.model_copy(update={"created_at":datetime.now(timezone.utc)-timedelta(minutes=6)}))
            wrapper.iface_invoke.Invoke.assert_called_once()

    def test_readback_verified(self):
        target=win(22,"Test app","test.exe")
        wrapper=Mock()
        native=wrapper.element_info.element
        native.GetRuntimeId.return_value=[1,2,3]
        native.CurrentIsPassword=False;native.CurrentIsOffscreen=False;native.CurrentIsEnabled=True
        iface=wrapper.iface_value
        iface.CurrentValue="Old";iface.CurrentIsReadOnly=False
        iface.SetValue.side_effect=lambda value:setattr(iface,"CurrentValue",value)
        with patch("app.desktop.action_selection.assert_target"),patch("app.desktop.action_selection.assert_action_live"),patch("app.desktop.action_selection.scan_candidates",return_value=[(control("Title",DesktopControlRole.EDIT,("value",)),wrapper)]):
            p=prepare_action_sync(Settings(),target,ActionRequest(action="set_text",label="Title",text="New"))
            self.assertTrue(execute_action_sync(Settings(),p)[0])
            iface.SetValue.assert_called_once_with("New")


class ApprovalTests(IsolatedAsyncioTestCase):
    async def test_preview_persisted_before_approval_and_resumed(self):
        with tempfile.TemporaryDirectory() as d:
            settings=Settings(data_dir=Path(d),enable_desktop_automation=True)
            engine=create_engine(settings)
            try:
                async with engine.begin() as c:
                    await c.run_sync(Base.metadata.create_all)
                sf=create_session_factory(engine)
                registry=ToolRegistry()
                for tool in (OpenNamedWindowTool,PrepareActionTool,ExecutePreparedActionTool):
                    registry.register(tool)
                target=win(22,"Untitled — Notepad","Notepad.exe")
                wrapper=Mock()
                wrapper.element_info.element.GetRuntimeId.return_value=[1,2,3]
                async def prepare(window,request):
                    with patch("app.desktop.action_selection.assert_target"),patch("app.desktop.action_selection.scan_candidates",return_value=[(control("File"),wrapper)]):
                        return prepare_action_sync(settings,window,request)
                mgr=N(list_windows=AsyncMock(return_value=[target]),get_active_window=AsyncMock(return_value=target),
                    prepare_semantic_action=AsyncMock(side_effect=prepare),
                    execute_semantic_action=AsyncMock(return_value=(False,"Invoke returned; outcome unverified.")))
                model=N(list_models=AsyncMock(side_effect=AssertionError("no model needed")),chat=AsyncMock(side_effect=AssertionError("no model needed")))
                orch=AgentOrchestrator(session_factory=sf,settings=settings,registry=registry,manager=model,event_bus=EventBus(),desktop_manager=mgr)
                async with sf() as s:
                    task=Task(public_id=uuid.uuid4().hex,instruction='Open Notepad and click "File"',status="queued",max_seconds=60,max_iterations=12)
                    s.add(task);await s.commit();tid=task.id
                with patch("app.tools.desktop.named.check_uia_available",return_value=(True,None)),patch("app.tools.desktop.semantic.check_uia_available",return_value=(True,None)):
                    await orch.run(tid)
                    mgr.execute_semantic_action.assert_not_awaited()
                    async with sf() as s:
                        task=await s.get(Task,tid)
                        self.assertEqual(task.status,"waiting_for_approval",task.result_summary)
                        approval=(await s.scalars(select(Approval).where(Approval.task_id==tid))).one()
                        exact=approval.payload["arguments"]["proposal"]
                        self.assertEqual(exact["control_name"],"File")
                        self.assertEqual(exact["window_handle"],target.handle)
                        await decide_approval(approval.id, ApprovalDecisionRequest(decision="granted"), session=s, bus=EventBus())
                    await orch.run(tid)
                    async with sf() as s:
                        task=await s.get(Task,tid)
                        self.assertEqual(task.status,"partially_completed",task.result_summary)
                    mgr.execute_semantic_action.assert_awaited_once()
                    self.assertEqual(mgr.execute_semantic_action.call_args.args[0].model_dump(mode="json"),exact)
                    model.chat.assert_not_awaited()
            finally:
                await engine.dispose()
