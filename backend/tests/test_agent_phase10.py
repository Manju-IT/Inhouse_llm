import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from app.agent.browser_route import browser_plan
from app.agent.email_route import email_plan
from app.agent.observer import observe
from app.agent.verifier import verify
from app.browser.manager import BrowserSessionManager, BrowserNotRunningError
from app.browser.observer import observe_page
from app.browser.urls import validate_url
from app.config import Settings
from app.database.enums import ObservationStatus, VerificationStatus
from app.tools.base import ToolPermanentError
from app.tools.executor import ToolExecutionResult
from app.tools.browser.workflow import BrowserVisitTool, VisitInput
from app.tools.browser.tabs import BrowserListTabsTool
from app.tools.browser.observation import BrowserObserveTool
from app.tools.integrations.gmail import GmailSearchTool
from app.tools.integrations.outlook import OutlookSearchTool
from app.tools.integrations._helpers import resolve_account

class Routes(unittest.TestCase):
    def test_malformed_url(self):
        for url in ("https://googlecom","https://user:pw@example.com", "file:///etc/passwd","https://example.com:99999", "https://example.com\\abc"):
            with self.subTest(url=url), self.assertRaises(ValueError): validate_url(url)
        self.assertEqual(browser_plan("Open https://googlecom and read the page.").steps[0].tool_input["url"],"https://googlecom")
    def test_valid_url(self):
        for url in ("https://google.com", "http://localhost:8765", "http://127.0.0.1:81", "http://[::1]:80","https://example.com/a?q=yes"):
            validate_url(url)
    def test_markdown(self):
        plan=browser_plan("Open [https://www.wikipedia.org](https://www.wikipedia.org) and inspect the search field.")
        self.assertTrue(plan.steps[0].tool_input["inspect_search"])
        self.assertIsNone(browser_plan("Open [https://a.com](https://b.com)"))
    def test_wikipedia(self):
        step=browser_plan("Search Wikipedia for artificial intelligence.").steps[0]
        self.assertIn("search=artificial+intelligence", step.tool_input["url"])
    def test_search_gmail(self):
        s=email_plan("find the schedule document in Gmail").steps[0]
        self.assertEqual(s.tool_id,"integrations.gmail_search")
        self.assertEqual(s.tool_input,{"query":"schedule document"})
    def test_search_outlook(self):
        s=email_plan("Search Outlook for invoices using account 12.").steps[0]
        self.assertEqual(s.tool_input,{"query":"invoices","account_id":12})
    def test_attachments(self):
        s=email_plan("Search Gmail for emails with attachments about schedule.").steps[0]
        self.assertEqual(s.tool_input,{"query":"schedule","has_attachments":True})
        s=email_plan('download outlook attachment "abc+" from message "def=" using account 2').steps[0]
        self.assertEqual(s.tool_input,{"attachment_id":"abc+","item_id":"def=","account_id":2})
    def test_read_and_list(self):
        self.assertEqual(email_plan('read gmail message "abc123" using account 2').steps[0].tool_id,"integrations.gmail_read_message")
        self.assertEqual(email_plan('list attachments for outlook message "abc123" using account 2').steps[0].tool_id,"integrations.outlook_list_attachments")
    def test_no_swallowed_actions(self):
        self.assertIsNone(email_plan("Search Gmail for invoices and delete them"))
        self.assertIsNone(email_plan("Find invoice in Documents"))
        self.assertIsNone(email_plan('read gmail message "bad id"'))

class EvidenceTests(unittest.TestCase):
    def check(self,cls,data,verified):
        obs=observe(tool_cls=cls,result=ToolExecutionResult(status=ObservationStatus.SUCCEEDED,output=data))
        self.assertEqual(verify(tool_cls=cls,observation=obs).status, VerificationStatus.VERIFIED if verified else VerificationStatus.UNVERIFIED)
        return obs
    def test_tabs(self):
        obs=self.check(BrowserListTabsTool,{"session_id":"s","total":1,"items":[{"tab_id":"t","url":"https://example.com","is_active":True}]},True)
        self.assertEqual(len(obs.evidence),2)
        self.check(BrowserListTabsTool,{"session_id":None,"total":0,"items":[]},True)
    def test_page(self):
        obs=self.check(BrowserObserveTool,{"observation_id":"o","tab_id":"t","url":"https://example.com","visible_text":"Hello"},True)
        self.assertEqual(len(obs.evidence),1)
        self.check(BrowserObserveTool,{"observation_id":"o","url":""},False)
        self.check(BrowserVisitTool,{"observation":{"observation_id":"o","url":"https://example.com"},"search_field_found":False},False)
    def test_email_empty_and_hits(self):
        self.check(GmailSearchTool,{"hits":[],"total":0,"account_id":1},True)
        obs=self.check(OutlookSearchTool,{"hits":[{"item_id":"x","title":"Invoice"}],"total":1,"account_id":1},True)
        self.assertEqual(len(obs.evidence),2)

class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.mgr=BrowserSessionManager(session_factory=MagicMock(),settings=Settings(data_dir=Path(self.temp.name)))
        self.context=MagicMock()
        self.mgr._context=self.context
    async def asyncTearDown(self):
        self.temp.cleanup()
    def page(self,url):
        page=MagicMock()
        page.is_closed.return_value=False
        page.url=url
        page.title=AsyncMock(return_value="Title")
        return page
    async def test_closed_tab_prunes_and_falls_back(self):
        p1,p2=self.page("https://example.com"), self.page("https://example.org")
        t1=self.mgr._register_page(p1); t2=self.mgr._register_page(p2)
        p2.is_closed.return_value=True
        self.assertEqual(self.mgr.active_tab_id(),t1)
        self.assertEqual([t.tab_id for t in await self.mgr.refresh_tabs()],[t1])
        with self.assertRaises(BrowserNotRunningError):self.mgr.get_page(t2)
    async def test_context_close_and_relaunch(self):
        p=self.page("https://example.com"); self.mgr._register_page(p)
        self.mgr._mark_context_closed(self.context)
        self.assertFalse(self.mgr.is_running())
        self.assertEqual(self.mgr.list_tabs(),[])
        self.mgr.launch=AsyncMock()
        await self.mgr.ensure_running()
        self.mgr.launch.assert_awaited_once()
    async def test_capture_failure(self):
        p=self.page("https://example.com")
        p.evaluate=AsyncMock(side_effect=RuntimeError("closed"))
        with self.assertRaises(RuntimeError):
            await observe_page(p,tab_id="t",settings=self.mgr.settings)
    async def test_bad_url_no_launch(self):
        self.mgr.ensure_running=AsyncMock()
        context=SimpleNamespace(services=SimpleNamespace(browser_manager=self.mgr),settings=SimpleNamespace(enable_browser_automation=True))
        with self.assertRaises(ToolPermanentError) as exc:
            await BrowserVisitTool().execute(VisitInput(url="https://googlecom"),context)
        self.assertEqual(exc.exception.code,"invalid_url")
        self.mgr.ensure_running.assert_not_awaited()

class AccountTests(unittest.IsolatedAsyncioTestCase):
    async def test_account_selection(self):
        repo=MagicMock()
        repo.list_by_provider=AsyncMock(return_value=[SimpleNamespace(id=1,status="connected"),SimpleNamespace(id=2,status="connected")])
        with patch("app.tools.integrations._helpers.IntegrationAccountRepository",return_value=repo):
            with self.assertRaises(ToolPermanentError) as exc:
                await resolve_account(MagicMock(),provider="gmail",account_id=None)
            self.assertEqual(exc.exception.code,"account_ambiguous")
            repo.get=AsyncMock(return_value=SimpleNamespace(id=2,status="connected",provider="gmail"))
            self.assertEqual((await resolve_account(MagicMock(),provider="gmail",account_id=2)).id,2)

class EmailToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_search_outputs_real_ids(self):
        from app.integrations.contracts import SearchHit, SearchHitList, IntegrationProvider, IntegrationItemType
        for cls, name, enum in [(GmailSearchTool, "gmail", IntegrationProvider.GMAIL),(OutlookSearchTool,"outlook",IntegrationProvider.OUTLOOK)]:
            with self.subTest(name=name):
                account=SimpleNamespace(id=7,account_key="account-key",email="local@example.com")
                hit=SearchHit(provider=enum, account_key=account.account_key,item_id="message-id",
                    item_type=IntegrationItemType.EMAIL,title="Schedule",snippet="Meeting agenda",retrieval_status="api")
                provider=SimpleNamespace(search=AsyncMock(return_value=SearchHitList([hit],next_page_token="next")))
                session=MagicMock()
                session.__aenter__=AsyncMock(return_value=session)
                session.__aexit__=AsyncMock(return_value=False)
                ctx=SimpleNamespace(session_factory=MagicMock(return_value=session),services=SimpleNamespace(integration_registry=SimpleNamespace(require=lambda n:provider)))
                with patch(f"app.tools.integrations.{name}.resolve_account",new=AsyncMock(return_value=account)):
                    result=await cls().execute(cls.input_schema(query="schedule",account_id=7),ctx)
                self.assertEqual(result.account_id,7)
                self.assertEqual(result.hits[0].item_id,"message-id")
                self.assertTrue(result.more_results_possible)
                self.assertEqual(provider.search.await_args.args[1].text,"schedule")

class TaskPipelineTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_end_to_end(self):
        import uuid
        from sqlalchemy import select
        from app.agent.orchestrator import AgentOrchestrator
        from app.agent.events import EventBus
        from app.database.base import Base
        from app.database.session import create_engine, create_session_factory
        from app.database.models import Task, ExecutionStep, IntegrationAccount
        from app.integrations.contracts import SearchHit, IntegrationProvider, IntegrationItemType
        from app.tools.registry import ToolRegistry
        with tempfile.TemporaryDirectory() as folder:
            settings=Settings(data_dir=Path(folder),enable_browser_automation=True)
            engine=create_engine(settings)
            sf=create_session_factory(engine)
            try:
                async with engine.begin() as db:
                    await db.run_sync(Base.metadata.create_all)
                async with sf() as db:
                    account=IntegrationAccount(provider="gmail",account_key="test",email="user@example.com",status="connected",auth_kind="api",keyring_service="test",keyring_username="test")
                    db.add(account)
                    await db.commit()
                registry=ToolRegistry()
                from app.tools.federated import FederatedSearchTool
                for cls in [GmailSearchTool,BrowserListTabsTool,BrowserVisitTool,FederatedSearchTool]:
                    registry.register(cls)
                model=SimpleNamespace(list_models=AsyncMock(side_effect=AssertionError("unexpected model discovery")),chat=AsyncMock(side_effect=AssertionError("unexpected model chat")))
                provider=SimpleNamespace(search=AsyncMock(return_value=[SearchHit(provider=IntegrationProvider.GMAIL,account_key="test",item_id="m1",item_type=IntegrationItemType.EMAIL,title="Schedule",snippet="Meeting")]))
                mgr=BrowserSessionManager(session_factory=sf,settings=settings)
                orchestrator=AgentOrchestrator(session_factory=sf,settings=settings,registry=registry,manager=model,event_bus=EventBus(),browser_manager=mgr,integration_registry=SimpleNamespace(require=lambda _: provider))
                for instruction, expected, token in [
                    ("Find schedule in Gmail", "completed", "1 matching email"),
                    ("Find schedule across Gmail and Outlook", "partially_completed", "1 distinct file/email matches"),
                    ("List open browser tabs.", "completed", "0 open dedicated"),
                    ("Open https://googlecom and read the page.", "failed", "Invalid hostname")
                ]:
                    async with sf() as db:
                        task=Task(public_id=uuid.uuid4().hex,instruction=instruction,status="queued",max_seconds=20)
                        db.add(task); await db.commit(); tid=task.id
                    await orchestrator.run(tid)
                    async with sf() as db:
                        result=await db.get(Task,tid)
                        self.assertEqual(result.status,expected,result.error or result.result_summary)
                        self.assertIn(token,result.error or result.result_summary)
                        row=(await db.scalars(select(ExecutionStep).where(ExecutionStep.task_id==tid))).first()
                        self.assertIsNotNone(row)
                        if expected=="completed":
                            self.assertEqual(row.verification_status,"verified")
                model.list_models.assert_not_awaited()
                model.chat.assert_not_awaited()
            finally:
                await engine.dispose()

if __name__ == "__main__":
    unittest.main()
