"""Local OCR + guarded visual perception + direct agent integration."""
from __future__ import annotations

import asyncio
import tempfile
import unittest
import subprocess
import uuid
import sys
from pathlib import Path
from types import SimpleNamespace as N, ModuleType
from unittest.mock import AsyncMock, Mock, patch

from sqlalchemy import select

from app.config import Settings
from app.agent.intent_router import desktop_plan
from app.agent.events import EventBus
from app.agent.orchestrator import AgentOrchestrator
from app.database.base import Base
from app.database.models import Task, ExecutionStep, TaskEvent
from app.database.session import create_engine, create_session_factory
from app.desktop.errors import DesktopActionError, DesktopProtectedWindowError, DesktopForegroundError
from app.desktop.ocr import OCRService, OCRResult, TextRegion, find_tesseract, parse_tsv
from app.desktop.screenshot import CapturedImage, ScreenshotService
from app.desktop.perception import PerceptionService, VisualObservation
from app.tools.base import ToolContext, ToolServices, ToolPermanentError
from app.tools.desktop.named import ReadWindowTextTool, OpenNamedWindowTool, SwitchNamedWindowTool
from app.tools.registry import ToolRegistry
from test_agent_phase7h import win

PNG = (Path(__file__).parent / "fixtures" / "ocr_probe.png").read_bytes()
HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
WORD1 = "5\t1\t1\t1\t1\t1\t10\t10\t55\t20\t93.5\tHello\n"
WORD2 = "5\t1\t1\t1\t1\t2\t70\t10\t60\t20\t88\tWorld\n"
WORD3 = "5\t1\t1\t1\t2\t1\t8\t45\t90\t22\t35\tUnclear\n"
TSV = (HEADER+WORD1+WORD2+WORD3).encode()
BOUNDS = (20, 30, 1020, 350)


class OCRTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()

    def test_real_tesseract_on_synthetic_fixture(self):
        if not find_tesseract(self.settings):
            self.skipTest("Tesseract not installed")
        result = OCRService(self.settings).recognize(PNG, 1000, 320, 5000)
        self.assertIn("LOCAL VISION 12345", result.text)
        self.assertGreaterEqual(len(result.regions), 3)
        for region in result.regions:
            x1,y1,x2,y2 = region.bounds
            self.assertTrue(0 <= x1 < x2 <= 1000 and 0 <= y1 < y2 <= 320)

    def test_grouped_words_and_coordinates(self):
        result = parse_tsv(TSV, 1000, 320, 5000)
        self.assertEqual(result.text, "Hello World\nUnclear")
        self.assertEqual(result.regions[0].bounds, (10, 10, 130, 30))
        self.assertEqual(result.regions[0].confidence, 90.8)
        self.assertEqual(result.regions[1].confidence, 35.0)

    def test_output_bounds_and_empty(self):
        limited = parse_tsv(TSV, 1000, 320, 6)
        self.assertEqual(len(limited.text), 6)
        self.assertTrue(limited.truncated)
        self.assertFalse(parse_tsv(HEADER.encode(), 1000, 320, 60).regions)
        out_of_bounds = parse_tsv((HEADER+WORD1.replace("\t10\t10\t55", "\t990\t10\t55")).encode(), 1000, 320, 100)
        self.assertTrue(out_of_bounds.truncated)
        self.assertFalse(out_of_bounds.text)

    def test_malformed_tsv_and_confidence(self):
        for raw in (b"garbage", TSV.replace(b"93.5", b"NaN"), TSV.replace(b"93.5", b"-1")):
            with self.subTest(raw=raw[:10]), self.assertRaisesRegex(DesktopActionError, "malformed"):
                parse_tsv(raw, 1000, 320, 5000)

    def test_disabled_and_invalid_image(self):
        svc = OCRService(Settings(desktop_ocr_enabled=False))
        with self.assertRaisesRegex(DesktopActionError, "disabled"):
            svc.recognize(PNG, 1000, 320, 100)
        with self.assertRaisesRegex(DesktopActionError, "Invalid or oversized"):
            svc.recognize(PNG, 200, 320, 100)
        with self.assertRaisesRegex(DesktopActionError, "Invalid or oversized"):
            svc.recognize(b"bad", 1000, 320, 100)

    def test_subprocess_timeout_and_error_no_stderr_leak(self):
        svc = OCRService(self.settings)
        with patch("app.desktop.ocr.find_tesseract", return_value="/local/tesseract"), patch("app.desktop.ocr.subprocess.run", side_effect=subprocess.TimeoutExpired("tesseract", 12)) as proc:
            with self.assertRaisesRegex(DesktopActionError, "timed out"):
                svc.recognize(PNG, 1000, 320, 100)
            self.assertFalse(proc.call_args.kwargs["shell"])
            self.assertEqual(proc.call_args.kwargs["input"], PNG)
            self.assertEqual(proc.call_args.args[0], ["/local/tesseract","stdin","stdout","-l","eng","--psm","11","tsv"])
        with patch("app.desktop.ocr.find_tesseract", return_value="/local/tesseract"), patch("app.desktop.ocr.subprocess.run", return_value=N(returncode=1, stderr=b"private", stdout=b"")):
            with self.assertRaisesRegex(DesktopActionError, "Tesseract failed") as cm:
                svc.recognize(PNG, 1000, 320, 100)
            self.assertNotIn("private", str(cm.exception))
        self.assertFalse(svc._busy.locked())


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.service = ScreenshotService(settings=Settings())
        self.w = win(10, "Visual Test", "test.exe")
        self.mockers = {
            "is_window": True, "get_foreground_window": self.w.handle,
            "is_window_visible": True, "is_window_iconic": False,
            "get_window_pid": self.w.process_id, "get_window_title": self.w.title,
            "get_extended_frame_bounds": BOUNDS, "visible_windows_above": [],
        }
        self.mocks = {}
        for name, value in self.mockers.items():
            p = patch("app.desktop.screenshot."+name, return_value=value)
            self.mocks[name] = p.start()
            self.addCleanup(p.stop)
        p = patch("app.desktop.screenshot.assert_not_protected")
        self.protect=p.start()
        self.addCleanup(p.stop)
        p=patch.object(self.service,"_require_available")
        p.start();self.addCleanup(p.stop)

    def test_occluded_window_and_unknown_z_order_rejected(self):
        self.mocks["visible_windows_above"].return_value = [(20,(50,50,100,100))]
        with self.assertRaisesRegex(DesktopActionError,"covers"):
            self.service.verify_target(self.w.handle,self.w.process_id,self.w.title)
        self.mocks["visible_windows_above"].return_value = None
        with self.assertRaisesRegex(DesktopActionError,"unobscured"):
            self.service.verify_target(self.w.handle,self.w.process_id,self.w.title)

    def test_protected_wrong_foreground_and_changed_pid_rejected(self):
        self.protect.side_effect = DesktopProtectedWindowError()
        with self.assertRaises(DesktopProtectedWindowError):
            self.service.verify_target(self.w.handle,self.w.process_id,self.w.title)
        self.protect.side_effect=None
        self.mocks["get_foreground_window"].return_value = 999
        with self.assertRaises(DesktopForegroundError):
            self.service.verify_target(self.w.handle,self.w.process_id,self.w.title)
        self.mocks["get_foreground_window"].return_value=self.w.handle
        self.mocks["get_window_pid"].return_value=999
        with self.assertRaisesRegex(DesktopActionError,"identity changed"):
            self.service.verify_target(self.w.handle,self.w.process_id,self.w.title)

    def mock_mss(self, monitor=None):
        mod=ModuleType("mss")
        tools=ModuleType("mss.tools")
        fake=Mock()
        fake.monitors=[{}, monitor or dict(left=0,top=0,width=1920,height=1080)]
        fake.grab.return_value=N(rgb=b"rgb",size=(1000,320))
        manager=Mock()
        manager.__enter__=Mock(return_value=fake)
        manager.__exit__=Mock(return_value=False)
        mod.mss=Mock(return_value=manager)
        tools.to_png=Mock(return_value=PNG)
        p=patch.dict(sys.modules,{"mss":mod,"mss.tools":tools})
        p.start();self.addCleanup(p.stop)
        return fake,tools

    def test_valid_capture_and_no_corrupt_png(self):
        native,_=self.mock_mss()
        img=self.service.capture_window(self.w.handle,expected_pid=self.w.process_id,expected_title=self.w.title)
        self.assertEqual(img.png_bytes,PNG)
        self.assertFalse(img.truncated)
        self.assertEqual(img.bounds,BOUNDS)
        native.grab.assert_called_once()
        self.service.settings.desktop_screenshot_max_bytes=1024
        with self.assertRaisesRegex(DesktopActionError,"byte limit"):
            self.service.capture_window(self.w.handle)

    def test_offscreen_or_moved_rejected(self):
        native,_=self.mock_mss(monitor=dict(left=0,top=0,width=400,height=300))
        with self.assertRaisesRegex(DesktopActionError,"one monitor"):
            self.service.capture_window(self.w.handle)
        native.grab.assert_not_called()
        native.monitors=[{},dict(left=0,top=0,width=1920,height=1080)]
        self.mocks["get_extended_frame_bounds"].side_effect=[BOUNDS,(30,30,1030,350)]
        with self.assertRaisesRegex(DesktopActionError,"moved during capture"):
            self.service.capture_window(self.w.handle)

    def test_pixel_limit_before_grab(self):
        native,_=self.mock_mss()
        with self.assertRaisesRegex(DesktopActionError,"pixel limit"):
            self.service.capture_window(self.w.handle,max_pixels=100)
        native.grab.assert_not_called()


class PerceptionTests(unittest.TestCase):
    def test_discard_result_if_window_moved_during_recognition(self):
        screenshot=Mock()
        screenshot.is_available.return_value=(True,None)
        screenshot.capture_for_ocr.return_value=CapturedImage(PNG,False,"window",BOUNDS,"2026-12-18T00:00:00Z",window_bounds=BOUNDS)
        screenshot.verify_ocr_capture.side_effect=DesktopActionError("Window moved during recognition")
        engine=Mock()
        engine.availability.return_value=(True,None)
        engine.recognize.return_value=parse_tsv(TSV,1000,320,1000)
        engine.settings=Settings()
        target=win(10,"Visual","visual.exe")
        with self.assertRaisesRegex(DesktopActionError,"moved during recognition"):
            PerceptionService(screenshot,engine).read(target,1000)
        screenshot.capture_for_ocr.assert_called_once_with(target.handle,expected_pid=target.process_id,expected_title=target.title,max_pixels=engine.settings.desktop_ocr_max_pixels,crop=None)

    def test_visual_observation_contains_no_png(self):
        screenshot=Mock()
        screenshot.is_available.return_value=(True,None)
        screenshot.capture_for_ocr.return_value=CapturedImage(PNG,False,"window",BOUNDS,"2026-12-18T00:00:00Z",window_bounds=BOUNDS)
        screenshot.verify_target.return_value=BOUNDS
        engine=Mock()
        engine.availability.return_value=(True,None)
        engine.recognize.return_value=parse_tsv(TSV,1000,320,1000)
        engine.settings=Settings()
        result=PerceptionService(screenshot,engine).read(win(),1000)
        self.assertEqual((result.width,result.height),(1000,320))
        self.assertEqual(result.result.text,"Hello World\nUnclear")
        self.assertFalse(hasattr(result,"png_bytes"))


def vision(conf=95, text="LOCAL VISION 12345"):
    regions=(TextRegion(0,text,(10,10,200,40),conf),) if text else ()
    return VisualObservation("snapshot-1","2026-12-18T00:00:00Z",1000,320,"eng", OCRResult(text,regions,False,conf if regions else None))


class ToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.w=win()
        self.mgr=N(get_active_window=AsyncMock(return_value=self.w),
                   read_visible_window_text=AsyncMock(return_value=("",True)),
                   visual_availability=Mock(return_value=(True,None)),
                   read_visual_window_text=AsyncMock(return_value=vision()))
        self.settings=Settings(enable_desktop_automation=True)
        self.ctx=ToolContext(self.settings,None,ToolRegistry(),ToolServices(desktop_manager=self.mgr),AsyncMock())
        self.tool=ReadWindowTextTool()

    async def run_read(self,**kwargs):
        return await self.tool.execute(self.tool.input_schema(**kwargs),self.ctx)

    async def test_accessible_first(self):
        self.mgr.read_visible_window_text.return_value=("Accessible text",False)
        result=await self.run_read()
        self.assertEqual(result.source,"accessibility")
        self.mgr.read_visual_window_text.assert_not_awaited()

    async def test_fallback_and_regions(self):
        result=await self.run_read()
        self.assertEqual(result.source,"ocr")
        self.assertTrue(result.verified)
        self.assertEqual(result.regions[0].bounds,(10,10,200,40))
        self.assertNotIn("png",result.model_dump_json())
        self.mgr.read_visual_window_text.assert_awaited_once_with(self.w,8000,region="auto")

    async def test_explicit_ocr_bypasses_uia(self):
        result=await self.run_read(mode="ocr")
        self.assertEqual(result.source,"ocr")
        self.mgr.read_visible_window_text.assert_not_awaited()

    async def test_accessibility_only_and_disabled_auto(self):
        with self.assertRaisesRegex(ToolPermanentError,"No accessible text"):
            await self.run_read(mode="accessibility")
        self.settings.desktop_ocr_auto_fallback=False
        with self.assertRaisesRegex(ToolPermanentError,"No accessible text"):
            await self.run_read()
        self.mgr.read_visual_window_text.assert_not_awaited()

    async def test_no_ocr_on_wrong_target_or_protected(self):
        with self.assertRaisesRegex(ToolPermanentError,"no longer active"):
            await self.run_read(mode="ocr",expected_handle=999,expected_process_id=self.w.process_id)
        self.mgr.get_active_window.return_value=N(**{**vars(self.w),"is_protected":True})
        with self.assertRaisesRegex(ToolPermanentError,"unprotected"):
            await self.run_read(mode="ocr")
        self.mgr.read_visual_window_text.assert_not_awaited()

    async def test_foreground_change_after_capture(self):
        self.mgr.get_active_window.side_effect=[self.w,self.w,win(999,"Other","other.exe")]
        with self.assertRaisesRegex(ToolPermanentError,"changed during reading"):
            await self.run_read(mode="ocr")

    async def test_no_recognized_text_and_low_confidence(self):
        self.mgr.read_visual_window_text.return_value=vision(text="")
        with self.assertRaisesRegex(ToolPermanentError,"no recognizable"):
            await self.run_read(mode="ocr")
        self.mgr.read_visual_window_text.return_value=vision(conf=25)
        result=await self.run_read(mode="ocr")
        self.assertFalse(result.verified)
        self.assertTrue(result.low_confidence)

    async def test_engine_missing_clear_error(self):
        self.mgr.visual_availability.return_value=(False,"Install Tesseract")
        with self.assertRaisesRegex(ToolPermanentError,"Install Tesseract"):
            await self.run_read(mode="ocr")


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    def test_direct_grammar_and_unsupported_clause(self):
        for instruction in ("Scan the active window.", "OCR the foreground window.", "Read the visible text in the current window using OCR."):
            plan=desktop_plan(instruction)
            self.assertEqual(plan.steps[0].tool_input["mode"],"ocr")
        plan=desktop_plan("Open Paint and read its text using OCR.")
        self.assertEqual([s.tool_id for s in plan.steps],["desktop.open_named_window","desktop.read_window_text"])
        self.assertEqual(plan.steps[-1].tool_input["mode"],"ocr")
        self.assertTrue(plan.steps[-1].rationale.startswith("bind_verified_window:"))
        self.assertIsNone(desktop_plan("Open Paint and OCR its window and delete everything."))

    async def test_persisted_ocr_workflow_no_llm(self):
        with tempfile.TemporaryDirectory() as folder:
            settings=Settings(data_dir=Path(folder),enable_desktop_automation=True)
            engine=create_engine(settings)
            try:
                async with engine.begin() as c:
                    await c.run_sync(Base.metadata.create_all)
                sf=create_session_factory(engine)
                async with sf() as s:
                    task=Task(public_id=uuid.uuid4().hex,instruction="Switch to Paint and OCR its window.",
                              status="queued",max_seconds=40,max_iterations=12)
                    s.add(task)
                    await s.commit()
                    tid=task.id
                window=win(77,"Untitled — Paint","mspaint.exe")
                mgr=N(list_windows=AsyncMock(return_value=[window]),
                      get_active_window=AsyncMock(return_value=window),
                      visual_availability=Mock(return_value=(True,None)),
                      read_visual_window_text=AsyncMock(return_value=vision()))
                registry=ToolRegistry()
                for tool in (SwitchNamedWindowTool,ReadWindowTextTool):
                    registry.register(tool)
                model=N(list_models=AsyncMock(side_effect=AssertionError("No LLM")),chat=AsyncMock(side_effect=AssertionError("No LLM")))
                orchestrator=AgentOrchestrator(session_factory=sf,settings=settings,registry=registry,
                            manager=model,event_bus=EventBus(),desktop_manager=mgr)
                await orchestrator.run(tid)
                async with sf() as s:
                    saved=await s.get(Task,tid)
                    rows=list((await s.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid).order_by(ExecutionStep.step_index))).all())
                    events=list((await s.scalars(select(TaskEvent).where(TaskEvent.task_id==tid))).all())
                    self.assertEqual(saved.status,"completed",saved.result_summary)
                    self.assertEqual(rows[-1].input_json["expected_handle"],77)
                    self.assertEqual(rows[-1].output_json["source"],"ocr")
                    self.assertEqual(rows[-1].output_json["text"],"LOCAL VISION 12345")
                    self.assertIn("desktop_ocr_capture",[e.payload.get("stage") for e in events])
                model.chat.assert_not_awaited()
            finally:
                await engine.dispose()
