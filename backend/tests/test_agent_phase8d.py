"""Visual grounding, pixel freshness, input boundary, and real approval resume."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace as N
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import Mock, AsyncMock, patch
import tempfile
import sys
import uuid
from PIL import Image, ImageDraw
from sqlalchemy import select

from app.config import Settings
from app.agent.intent_router import desktop_plan
from app.agent.orchestrator import AgentOrchestrator
from app.agent.events import EventBus
from app.agent.task_recovery import expire_waiting_approvals
from app.api.v1.approvals import decide_approval
from app.schemas.approvals import ApprovalDecisionRequest
from app.database.base import Base
from app.database.session import create_engine,create_session_factory
from app.database.models import Task, Approval, ExecutionStep
from app.desktop.action_selection import ActionRequest
from app.desktop.errors import DesktopActionError
from app.desktop.ocr import OCRResult, TextRegion, OCRService, find_tesseract
from app.desktop.screenshot import CapturedImage
from app.desktop.visual_action import VisualActionService, VisualClickProposal, select_label, fingerprint, change_fraction
from app.desktop.visual_pointer import absolute_coordinates, send_single_click, verify_pointer_target
from app.tools.desktop.named import OpenNamedWindowTool
from app.tools.desktop.semantic import PrepareActionTool,ExecutePreparedActionTool,ExecuteInput
from app.tools.base import ToolContext, ToolServices, ToolPermanentError
from app.tools.registry import ToolRegistry
from test_agent_phase7h import win

WINDOW=(-300,50,100,250)
BOX=(40,60,80,78)
REGION=TextRegion(0,"File",BOX,96.0,93.2)


def ocr(*regions, truncated=False):
    return OCRResult("\n".join(r.text for r in regions),tuple(regions),truncated,92.0)


def capture(*, altered=False, overlays=(), full_change=False, bounds=WINDOW):
    im=Image.new("RGB",(bounds[2]-bounds[0],bounds[3]-bounds[1]),"white")
    draw=ImageDraw.Draw(im)
    draw.rectangle(BOX,fill=(10,10,10) if not altered else (100,100,100))
    if full_change:
        draw.rectangle((100,90,350,180),fill="black")
    stream=BytesIO();im.save(stream,format="PNG")
    return CapturedImage(stream.getvalue(),False,"window",bounds,"2026-12-18T00:00:00Z",
                         bounds,tuple(overlays),0.01 if overlays else 0,"window")


def setup_service():
    screenshot=Mock()
    engine=Mock()
    engine.recognize.return_value=ocr(REGION)
    service=VisualActionService(Settings(),screenshot,engine)
    service.availability=Mock(return_value=(True,None))
    service._capture=Mock(return_value=capture())
    return service


def prepare(service=None):
    svc=service or setup_service()
    target=win(22,"Test App","test.exe")
    req=ActionRequest(action="click",strategy="visual",label="File")
    with patch("app.desktop.visual_action.verify_pointer_target"):
        proposal=svc.prepare(target,req)
    return svc,proposal


class LabelTests(TestCase):
    def test_exact_and_duplicate(self):
        self.assertEqual(select_label(" file ",ocr(REGION)),REGION)
        with self.assertRaisesRegex(DesktopActionError,"No exact"):
            select_label("File",ocr(replace(REGION,text="File Manager")))
        with self.assertRaisesRegex(DesktopActionError,"Multiple"):
            select_label("File",ocr(REGION,replace(REGION,index=1,confidence=40)))
        with self.assertRaisesRegex(DesktopActionError,"insufficient"):
            select_label("File",ocr(replace(REGION,minimum_confidence=65)))
        with self.assertRaisesRegex(DesktopActionError,"incomplete"):
            select_label("File",ocr(REGION,truncated=True))
        with self.assertRaisesRegex(DesktopActionError,"at least two"):
            select_label("X",ocr(replace(REGION,text="X")))

    def test_geometry_negative_coordinates_and_mask(self):
        point,digest=fingerprint(capture(),BOX)
        self.assertEqual(point,(-240,119))
        self.assertEqual(len(digest),64)
        self.assertNotEqual(digest,fingerprint(capture(altered=True),BOX)[1])
        self.assertEqual(fingerprint(capture(overlays=((0,150,30,180),)),BOX),(point,digest))
        with self.assertRaisesRegex(DesktopActionError,"overlaps"):
            fingerprint(capture(overlays=((-260,109,-239,132),)),BOX)
        with self.assertRaises(DesktopActionError):
            fingerprint(capture(),(-1,10,30,40))
        self.assertEqual(absolute_coordinates(-300,50,(-300,50,400,200)),(81,163))

    def test_pixel_change(self):
        self.assertEqual(change_fraction(capture(),capture()),0)
        self.assertGreater(change_fraction(capture(),capture(full_change=True)),.005)
        with self.assertRaises(DesktopActionError):
            change_fraction(capture(),capture(overlays=((0,150,30,180),)))

    def test_ocr_real_fixture(self):
        settings=Settings()
        if not find_tesseract(settings):
            self.skipTest("Tesseract not installed")
        png=(Path(__file__).parent/"fixtures"/"ocr_probe.png").read_bytes()
        result=OCRService(settings).recognize(png,1000,320,16000)
        target=select_label("LOCAL VISION 12345",result)
        self.assertGreaterEqual(target.minimum_confidence,85)

    def test_router_no_coordinates_or_extra_clauses(self):
        p=desktop_plan('Open Paint and visually click "File"')
        self.assertEqual(p.steps[1].tool_input,{"action":"click","label":"File","strategy":"visual"})
        self.assertEqual(p.steps[1].rationale,"bind_verified_window:action_window")
        self.assertIsNone(desktop_plan('Open Paint and visually click "File" then delete all'))
        self.assertEqual(desktop_plan('Visual click "File" in the active window').steps[0].tool_input["strategy"],"visual")
        with self.assertRaises(ValueError):
            ActionRequest(action="click",label="File",strategy="visual",x=100,y=100)

class VisualExecutionTests(TestCase):
    def test_preview_and_roundtrip_no_pixels(self):
        svc=setup_service()
        with patch("app.desktop.visual_action.send_single_click") as click:
            svc,p=prepare(svc)
            click.assert_not_called()
            self.assertEqual(svc._capture.call_count,2)
        raw=p.model_dump(mode="json")
        self.assertNotIn("png_bytes",raw)
        restored=ExecuteInput(proposal_id=p.proposal_id,proposal=raw)
        self.assertIsInstance(restored.proposal,VisualClickProposal)

    def test_pixels_changed_no_click(self):
        svc,p=prepare()
        svc._capture.return_value=capture(altered=True)
        with patch("app.desktop.visual_action.send_single_click") as click:
            with self.assertRaisesRegex(DesktopActionError,"pixels"):
                svc.execute(p)
            click.assert_not_called()

    def test_change_during_ocr_no_click(self):
        svc,p=prepare();svc._capture.side_effect=[capture(),capture(altered=True)]
        with patch("app.desktop.visual_action.send_single_click") as click:
            with self.assertRaisesRegex(DesktopActionError,"pixels"):
                svc.execute(p)
            click.assert_not_called()

    def test_ambiguous_after_approval_no_click(self):
        svc,p=prepare()
        svc.ocr.recognize.return_value=ocr(REGION,replace(REGION,index=1))
        with patch("app.desktop.visual_action.send_single_click") as click:
            with self.assertRaisesRegex(DesktopActionError,"Multiple"):
                svc.execute(p)
            click.assert_not_called()

    def test_expired_and_occluded_no_click(self):
        svc,p=prepare()
        with patch("app.desktop.visual_action.send_single_click") as click:
            stale=p.model_copy(update={"created_at":datetime.now(timezone.utc)-timedelta(minutes=6)})
            with self.assertRaisesRegex(DesktopActionError,"expired"):
                svc.execute(stale)
            svc._capture.return_value=capture(overlays=((0,150,30,180),))
            with self.assertRaisesRegex(DesktopActionError,"covering regions"):
                svc.execute(p)
            click.assert_not_called()

    def test_hit_test_and_emergency_stop_no_click(self):
        svc,p=prepare()
        with patch("app.desktop.visual_action.verify_pointer_target",side_effect=DesktopActionError("Wrong owner")),patch("app.desktop.visual_action.send_single_click") as click:
            with self.assertRaisesRegex(DesktopActionError,"Wrong owner"):
                svc.execute(p)
            click.assert_not_called()
        with patch("app.desktop.visual_action.verify_pointer_target"),patch("app.desktop.visual_action.assert_action_live",side_effect=DesktopActionError("Stopped")),patch("app.desktop.visual_action.send_single_click") as click:
            with self.assertRaisesRegex(DesktopActionError,"Stopped"):
                svc.execute(p)
            click.assert_not_called()

    def test_one_click_then_observation(self):
        for after,expected in ((capture(full_change=True),"changed"),(capture(),"unchanged"),(DesktopActionError("changed window"),"unavailable")):
            with self.subTest(expected=expected):
                svc,p=prepare();svc._capture.side_effect=[capture(),capture(),after]
                with patch("app.desktop.visual_action.verify_pointer_target"),patch("app.desktop.visual_action.assert_action_live"),patch("app.desktop.visual_action.sleep"),patch("app.desktop.visual_action.send_single_click") as click:
                    result=svc.execute(p)
                    click.assert_called_once_with(p.window_handle,p.point)
                self.assertEqual(result.screen_change,expected)
                self.assertIn("not",result.message)

class NativeBoundaryTests(TestCase):
    def test_send_input_single_batch_and_partial_release(self):
        metrics=Mock(side_effect=lambda index:{76:-300,77:50,78:400,79:200}[index])
        api=N(GetSystemMetrics=metrics)
        for returned in (3,2):
            send=Mock(side_effect=[returned,1])
            windll=N(user32=N(SendInput=send))
            with patch.dict(sys.modules,{"win32api":api}),patch("app.desktop.visual_pointer.ctypes.windll",windll,create=True),patch("app.desktop.visual_pointer.verify_pointer_target"),patch("app.desktop.visual_pointer.assert_action_live"):
                if returned==3:
                    send_single_click(22,(-240,119))
                else:
                    with self.assertRaisesRegex(DesktopActionError,"complete input"):
                        send_single_click(22,(-240,119))
            batch=send.call_args_list[0].args
            self.assertEqual(batch[0],3)
            self.assertEqual([e.mi.dwFlags for e in batch[1]],[0xC001,2,4])
            if returned==2:
                self.assertEqual(send.call_count,2)
                self.assertEqual(send.call_args_list[1].args[1][0].mi.dwFlags,4)
            else:
                self.assertEqual(send.call_count,1)

    def test_actual_hit_test_contract(self):
        gui=N(WindowFromPoint=Mock(return_value=33),IsWindowEnabled=Mock(return_value=True))
        api=N(GetAsyncKeyState=Mock(return_value=0))
        ancestor=Mock(return_value=22)
        with patch.dict(sys.modules,{"win32gui":gui,"win32api":api}),patch("app.desktop.visual_pointer.ctypes.windll",N(user32=N(GetAncestor=ancestor)),create=True),patch("app.desktop.visual_pointer.is_available",return_value=True),patch("app.desktop.visual_pointer.get_foreground_window",return_value=22),patch("app.desktop.visual_pointer.ensure_dpi_aware"):
            verify_pointer_target(22,(-240,119))
            gui.WindowFromPoint.assert_called_once_with((-240,119))
            ancestor.return_value=77
            with self.assertRaisesRegex(DesktopActionError,"owns"):
                verify_pointer_target(22,(-240,119))
            ancestor.return_value=22
            api.GetAsyncKeyState.return_value=0x8000
            with self.assertRaisesRegex(DesktopActionError,"Release"):
                verify_pointer_target(22,(-240,119))


class IntegrationTests(IsolatedAsyncioTestCase):
    async def run_workflow(self, approve):
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings(data_dir=Path(directory),enable_desktop_automation=True)
            engine=create_engine(settings)
            try:
                async with engine.begin() as c:
                    await c.run_sync(Base.metadata.create_all)
                sf=create_session_factory(engine)
                registry=ToolRegistry()
                for tool in (OpenNamedWindowTool,PrepareActionTool,ExecutePreparedActionTool):
                    registry.register(tool)
                target=win(22,"Untitled — Notepad","Notepad.exe")
                svc=setup_service()
                async def preview(window,req):
                    return svc.prepare(window,req)
                async def execute(proposal):
                    svc._capture.side_effect=[capture(),capture(),capture(full_change=True)]
                    return svc.execute(proposal)
                mgr=N(list_windows=AsyncMock(return_value=[target]),get_active_window=AsyncMock(return_value=target),
                    prepare_semantic_action=AsyncMock(side_effect=DesktopActionError("No UIA match",code="action_target_not_found")),
                    visual_action_availability=Mock(return_value=(True,None)),
                    prepare_visual_action=AsyncMock(side_effect=preview),execute_visual_action=AsyncMock(side_effect=execute))
                model=N(list_models=AsyncMock(side_effect=AssertionError("No model needed")),chat=AsyncMock(side_effect=AssertionError("No model needed")))
                orch=AgentOrchestrator(session_factory=sf,settings=settings,registry=registry,manager=model,event_bus=EventBus(),desktop_manager=mgr)
                async with sf() as s:
                    task=Task(public_id=uuid.uuid4().hex,instruction='Open Notepad and click "File"',status="queued",max_seconds=60,max_iterations=12)
                    s.add(task);await s.commit();tid=task.id
                with patch("app.tools.desktop.named.check_uia_available",return_value=(True,None)),patch("app.tools.desktop.semantic.check_uia_available",return_value=(True,None)),patch("app.desktop.visual_action.verify_pointer_target"),patch("app.desktop.visual_action.assert_action_live"),patch("app.desktop.visual_action.sleep"),patch("app.desktop.visual_action.send_single_click") as click:
                    await orch.run(tid)
                    async with sf() as s:
                        task=await s.get(Task,tid)
                        self.assertEqual(task.status,"waiting_for_approval",task.result_summary)
                        approval=(await s.scalars(select(Approval).where(Approval.task_id==tid))).one()
                        exact=approval.payload["arguments"]["proposal"]
                        self.assertEqual(exact["method"],"visual_click")
                        self.assertEqual(exact["control_name"],"File")
                        self.assertEqual(exact["window_handle"],target.handle)
                        click.assert_not_called()
                        response=await decide_approval(approval.id, ApprovalDecisionRequest(decision="granted" if approve else "denied"), session=s,bus=EventBus())
                        self.assertIsNotNone(response.expires_at.tzinfo)
                    if approve:
                        await orch.run(tid)
                        async with sf() as s:
                            task=await s.get(Task,tid)
                            self.assertEqual(task.status,"partially_completed",task.result_summary)
                            row=(await s.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid,ExecutionStep.tool_name=="desktop.execute_prepared_action",ExecutionStep.status=="succeeded"))).one()
                            self.assertEqual(row.output_json["screen_change"],"changed")
                            self.assertFalse(row.output_json["verified"])
                        click.assert_called_once_with(target.handle,tuple(exact["point"]))
                    else:
                        async with sf() as s:
                            self.assertEqual((await s.get(Task,tid)).status,"interrupted")
                        click.assert_not_called()
                    mgr.prepare_semantic_action.assert_awaited_once()
                    mgr.prepare_visual_action.assert_awaited_once()
                    model.chat.assert_not_awaited()
            finally:
                await engine.dispose()

    async def test_approved_visual_fallback(self):
        await self.run_workflow(True)

    async def test_denied_visual_fallback(self):
        await self.run_workflow(False)

    async def test_expired_approval_wait_is_interrupted(self):
        with tempfile.TemporaryDirectory() as d:
            settings=Settings(data_dir=Path(d))
            engine=create_engine(settings)
            try:
                async with engine.begin() as c:
                    await c.run_sync(Base.metadata.create_all)
                sf=create_session_factory(engine)
                async with sf() as session:
                    task=Task(public_id=uuid.uuid4().hex,instruction="click",status="waiting_for_approval")
                    session.add(task);await session.flush()
                    approval=Approval(task_id=task.id,scope="tool:desktop.execute_prepared_action",risk_level="local_reversible",payload={},status="pending",expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
                    session.add(approval);await session.commit();tid=task.id;aid=approval.id
                bus=EventBus();queue=await bus.subscribe(tid)
                self.assertEqual(await expire_waiting_approvals(sf,bus=bus),1)
                self.assertEqual(await expire_waiting_approvals(sf,bus=bus),0)
                async with sf() as session:
                    self.assertEqual((await session.get(Task,tid)).status,"interrupted")
                    self.assertEqual((await session.get(Approval,aid)).status,"expired")
                self.assertEqual((await queue.get())["kind"],"approval.decided")
                self.assertEqual((await queue.get())["kind"],"task.failed")
            finally:
                await engine.dispose()

    async def test_no_visual_fallback_for_semantic_ambiguity(self):
        mgr=N(get_active_window=AsyncMock(return_value=win(22,"Test App","test.exe")),
              prepare_semantic_action=AsyncMock(side_effect=DesktopActionError("Multiple controls",code="action_target_ambiguous")),
              visual_action_availability=Mock(return_value=(True,None)),prepare_visual_action=AsyncMock())
        ctx=ToolContext(Settings(enable_desktop_automation=True),None,ToolRegistry(),ToolServices(desktop_manager=mgr))
        with patch("app.tools.desktop.semantic.check_uia_available",return_value=(True,None)):
            with self.assertRaisesRegex(ToolPermanentError,"Multiple controls"):
                await PrepareActionTool().execute(ActionRequest(action="click",label="File"),ctx)
        mgr.prepare_visual_action.assert_not_awaited()
