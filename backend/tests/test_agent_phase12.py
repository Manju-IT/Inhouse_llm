import unittest
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from sqlalchemy import select
from app.agent.composed_route import composed_plan
from app.agent.orchestrator import AgentOrchestrator
from app.agent.events import EventBus
from app.config import Settings
from app.database.base import Base
from app.database.session import create_engine, create_session_factory
from app.database.models import Task, ExecutionStep, IntegrationAccount, PermissionPolicy, Approval
from app.database.enums import ExtractionStatus
from app.integrations.contracts import SearchHit, SearchHitList, IntegrationProvider, IntegrationItemType, AttachmentRef
from app.integrations.attachments import EnrichedAttachment
from app.tools.initial import register_initial_tools
from app.tools.registry import ToolRegistry

class RouteTests(unittest.TestCase):
    def test_filename_and_composed(self):
        plan=composed_plan('Find attachment "schedule.pdf" in Gmail and download and read it')
        self.assertEqual(len(plan.steps),3)
        self.assertEqual(plan.steps[0].tool_input["raw_query"],'filename:"schedule.pdf"')
        self.assertEqual(plan.steps[2].depends_on,["mail_discover"])
        self.assertTrue(plan.steps[2].tool_input["require_text"])
        self.assertIsNone(composed_plan("Find schedule in Gmail and send it"))
        self.assertIsNone(composed_plan("Find schedule in Gmail and download its attachment then delete the email"))
        self.assertEqual(composed_plan("Find schedule in Gmail and list attachments").steps[1].tool_id,"integrations.gmail_list_attachments")

class PipelineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.settings=Settings(data_dir=Path(self.tmp.name))
        self.engine=create_engine(self.settings)
        self.sf=create_session_factory(self.engine)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with self.sf() as db:
            db.add(IntegrationAccount(provider="gmail",account_key="test",email="a@example.com",status="connected",auth_kind="api",keyring_service="test",keyring_username="test"))
            await db.commit()
        self.registry=ToolRegistry()
        register_initial_tools(self.registry)
        self.model=SimpleNamespace(list_models=AsyncMock(side_effect=AssertionError("model used")),chat=AsyncMock(side_effect=AssertionError("model used")))
        self.provider=SimpleNamespace(search=AsyncMock(return_value=[self.hit("m1"),self.hit("m2")]),
            list_attachments=AsyncMock(side_effect=self.attachments))
        self.attachment_service=SimpleNamespace(fetch_and_extract=AsyncMock(return_value=self.enriched()))
        self.orchestrator=AgentOrchestrator(session_factory=self.sf,settings=self.settings,registry=self.registry,
            manager=self.model,event_bus=EventBus(),integration_registry=SimpleNamespace(require=lambda _:self.provider),
            attachment_service=self.attachment_service)
    async def asyncTearDown(self):
        await self.engine.dispose()
        self.tmp.cleanup()
        self.model.list_models.assert_not_awaited()
        self.model.chat.assert_not_awaited()
    def hit(self,id):
        return SearchHit(provider=IntegrationProvider.GMAIL,account_key="test",item_id=id,item_type=IntegrationItemType.EMAIL,title="Schedule "+id,snippet="Test",has_attachments=True)
    async def attachments(self,account,item_id):
        return [AttachmentRef(item_id=item_id,attachment_id="att-"+item_id,
            filename="schedule.pdf" if item_id=="m2" else "other.pdf",mime_type="application/pdf",size_bytes=123)]
    def enriched(self,status=ExtractionStatus.SUCCESS,text="Schedule contents",truncated=False):
        f=Path(self.tmp.name)/"schedule.pdf"; f.write_bytes(b"test")
        return EnrichedAttachment(provider="gmail",account_key="test",item_id="m2",attachment_id="att-m2",filename="schedule.pdf",
            mime_type="application/pdf",size_bytes=4,content_hash=None,local_path=str(f),parent_title="Schedule",
            parent_url=None,extraction_status=status,extracted_text=text,extracted_char_count=len(text),
            extracted_word_count=len(text.split()),extracted_sections=1,document_kind="pdf",truncated=truncated)
    async def run_task(self,instruction='Find attachment "schedule.pdf" in Gmail and download and read it'):
        async with self.sf() as db:
            t=Task(public_id=uuid.uuid4().hex,instruction=instruction,status="queued",max_seconds=30)
            db.add(t);await db.commit(); tid=t.id
        await self.orchestrator.run(tid)
        return tid
    async def result(self,tid):
        async with self.sf() as db:
            task=await db.get(Task,tid)
            steps=(await db.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid).order_by(ExecutionStep.step_index))).all()
            return task,steps
    async def test_unique_attachment_among_several_messages(self):
        tid=await self.run_task()
        t,steps=await self.result(tid)
        self.assertEqual(t.status,"completed",t.error or t.result_summary)
        self.assertEqual([s.tool_name for s in steps],["integrations.gmail_search","integrations.discover_attachments","integrations.gmail_retrieve_attachment"])
        self.assertEqual(steps[-1].input_json,{"account_id":1,"item_id":"m2","attachment_id":"att-m2"})
        self.attachment_service.fetch_and_extract.assert_awaited_once()
    async def test_ambiguous_or_bounded_never_downloads(self):
        self.provider.list_attachments.side_effect=None
        self.provider.list_attachments.return_value=[AttachmentRef(item_id="a",attachment_id="a",filename="schedule.pdf",mime_type="application/pdf",size_bytes=10)]
        tid=await self.run_task()
        t,steps=await self.result(tid)
        self.assertEqual(t.status,"partially_completed",t.error or t.result_summary)
        self.assertEqual(len(steps),2)
        self.provider.search.return_value=SearchHitList([self.hit("m2")],next_page_token="more")
        tid=await self.run_task()
        t,steps=await self.result(tid)
        self.assertEqual(t.status,"partially_completed",t.error or t.result_summary)
        self.attachment_service.fetch_and_extract.assert_not_awaited()
    async def test_child_policy_denied(self):
        async with self.sf() as db:
            db.add(PermissionPolicy(scope="tool:integrations.gmail_list_attachments",risk_level="read_only",decision="deny"))
            await db.commit()
        t,steps=await self.result(await self.run_task())
        self.assertEqual(t.status,"partially_completed",t.error or t.result_summary)
        self.provider.list_attachments.assert_not_awaited()
        self.attachment_service.fetch_and_extract.assert_not_awaited()
    async def test_text_extraction_partial(self):
        self.attachment_service.fetch_and_extract.return_value=self.enriched(ExtractionStatus.UNSUPPORTED,"")
        t,steps=await self.result(await self.run_task())
        self.assertEqual(t.status,"partially_completed",t.error or t.result_summary)
        self.assertIn("complete text extraction",t.result_summary)
    async def test_read_and_list_unique_message(self):
        self.provider.search.return_value=[self.hit("m2")]
        self.provider.fetch=AsyncMock(return_value=SimpleNamespace(body_text="Schedule body",attachments=[],hit=self.hit("m2")))
        t,steps=await self.result(await self.run_task("Find schedule in Gmail and read the email"))
        self.assertEqual(t.status,"completed",t.error or t.result_summary)
        self.assertEqual(steps[-1].output_json["body_text"],"Schedule body")
        t,steps=await self.result(await self.run_task("Find schedule in Gmail and list attachments"))
        self.assertEqual(t.status,"completed",t.error or t.result_summary)
        self.assertEqual(steps[-1].input_json["item_id"],"m2")
        self.attachment_service.fetch_and_extract.assert_not_awaited()

    async def test_approval_binding_and_resume(self):
        async with self.sf() as db:
            db.add(PermissionPolicy(scope="tool:integrations.gmail_retrieve_attachment",risk_level="local_reversible",decision="require_approval"))
            await db.commit()
        tid=await self.run_task()
        t,steps=await self.result(tid)
        self.assertEqual(t.status,"waiting_for_approval",t.error or t.result_summary)
        self.attachment_service.fetch_and_extract.assert_not_awaited()
        async with self.sf() as db:
            a=(await db.scalars(select(Approval).where(Approval.task_id==tid))).one()
            self.assertEqual(a.payload["arguments"],{"account_id":1,"item_id":"m2","attachment_id":"att-m2"})
            a.status="granted";a.decided_at=datetime.now(timezone.utc)
            task=await db.get(Task,tid);task.status="queued"
            await db.commit()
        await self.orchestrator.run(tid)
        t,steps=await self.result(tid)
        self.assertEqual(t.status,"completed",t.error or t.result_summary)
        self.attachment_service.fetch_and_extract.assert_awaited_once()
        self.provider.search.assert_awaited_once()
