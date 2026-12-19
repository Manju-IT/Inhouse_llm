import asyncio
import tempfile
import logging
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.database.models import IntegrationOAuthState
from app.database.repositories.integration import OAuthStateRepository
from app.agent.federated_route import federated_plan
from app.agent.browser_route import browser_plan
from app.logging_config import JsonFormatter
from app.tools.federated import FederatedSearchTool, FederatedInput
from app.tools.filesystem.filename_search import SearchFilesTool
from app.tools.filesystem.content_search import SearchContentTool
from app.tools.executor import ToolExecutionResult
from app.database.enums import PermissionDecision, ObservationStatus, VerificationStatus
from app.agent.observer import observe
from app.agent.verifier import verify
from app.tools.browser.workflow import BrowserVisitTool

class OAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite_state_expiry_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine=create_async_engine("sqlite+aiosqlite:///"+str(Path(tmp)/"oauth.db"))
            sf=async_sessionmaker(engine,expire_on_commit=False)
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(IntegrationOAuthState.__table__.create)
                async with sf() as db:
                    for key,ttl in [("valid",600),("expired",-5),("race",600)]:
                        await OAuthStateRepository(db).create(provider="gmail",state=key,code_verifier="test",redirect_uri="http://127.0.0.1",scopes=[],ttl_seconds=ttl)
                    await db.commit()
                async def consume(key,provider="gmail"):
                    async with sf() as db:
                        row=await OAuthStateRepository(db).consume(provider=provider,state=key)
                        await db.commit()
                        return row
                self.assertIsNone(await consume("valid","outlook"))
                self.assertIsNotNone(await consume("valid"))
                self.assertIsNone(await consume("valid"))
                self.assertIsNone(await consume("expired"))
                first,second=await asyncio.gather(consume("race"),consume("race"))
                self.assertEqual(sum(x is not None for x in (first,second)),1)
            finally:
                await engine.dispose()
    async def test_mail_scope_required_before_credentials_saved(self):
        from app.config import Settings
        from app.integrations.gmail import GmailProvider
        from app.integrations.outlook import OutlookProvider
        from app.integrations.errors import IntegrationAuthError
        with tempfile.TemporaryDirectory() as folder:
            engine = create_async_engine("sqlite+aiosqlite:///" + str(Path(folder)/"oauth.db"))
            sf = async_sessionmaker(engine, expire_on_commit=False)
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(IntegrationOAuthState.__table__.create)
                for provider, cls in [("gmail", GmailProvider), ("outlook", OutlookProvider)]:
                    async with sf() as db:
                        await OAuthStateRepository(db).create(provider=provider,state="scope",code_verifier="test",redirect_uri="http://127.0.0.1",scopes=[],ttl_seconds=600)
                        await db.commit()
                    credentials = MagicMock()
                    instance = cls(settings=Settings(data_dir=Path(folder)),credentials=credentials,session_factory=sf)
                    with patch.object(instance, "_oauth",return_value=SimpleNamespace(exchange_code=AsyncMock(return_value=SimpleNamespace(scopes=("openid","email"), access_token="fake")))):
                        with self.assertRaisesRegex(IntegrationAuthError,"Mail-reading permission"):
                            await instance.connect_finish(state="scope",code="fake")
                    credentials.save_tokens.assert_not_called()
            finally:
                await engine.dispose()

    def test_access_log_redaction(self):
        record=logging.LogRecord("uvicorn.access",logging.INFO,"",0,'GET /api/v1/integrations/oauth/callback/gmail?code=secret&state=secret HTTP/1.1',(),None)
        text=JsonFormatter().format(record)
        self.assertNotIn("secret",text)
        self.assertIn("redacted",text)

class RouteTests(unittest.TestCase):
    def test_route(self):
        self.assertEqual(federated_plan("Find resume everywhere").steps[0].tool_input,{"query":"resume","sources":["files","gmail","outlook"]})
        self.assertEqual(federated_plan("Search invoices across Gmail and Outlook.").steps[0].tool_input["sources"],["gmail","outlook"])
        self.assertIsNone(federated_plan("Search resume in Gmail"))
        self.assertIsNone(federated_plan("Find resume and delete it everywhere"))
    def test_browser_read_vs_search(self):
        self.assertEqual(browser_plan("Read the currently open webpage.").steps[0].tool_id,"browser.read_text")
        self.assertTrue(browser_plan("Open https://example.com and read the page.").steps[0].tool_input["read_full"])
        for explicit,expected in [(False,VerificationStatus.VERIFIED),(True,VerificationStatus.UNVERIFIED)]:
            obs=observe(tool_cls=BrowserVisitTool,result=ToolExecutionResult(status=ObservationStatus.SUCCEEDED,output={"observation":{"url":"https://example.com","observation_id":"obs","visible_text":"x","truncated_text":True},"read_full":explicit}))
            self.assertEqual(verify(tool_cls=BrowserVisitTool,observation=obs).status,expected)
class SearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_and_child_policy(self):
        from app.tools.registry import ToolRegistry
        from app.config import Settings
        from app.tools.base import ToolContext, ToolServices
        from app.database.base import Base
        from app.database.models import PermissionPolicy
        with tempfile.TemporaryDirectory() as tmp:
            engine=create_async_engine("sqlite+aiosqlite:///"+str(Path(tmp)/"test.db"))
            sf=async_sessionmaker(engine,expire_on_commit=False)
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all)
                async with sf() as db:
                    db.add(PermissionPolicy(scope="tool:filesystem.search_content",risk_level="read_only",decision="deny"))
                    await db.commit()
                reg=ToolRegistry()
                for cls in (SearchFilesTool,SearchContentTool):reg.register(cls)
                ctx=ToolContext(settings=Settings(data_dir=Path(tmp),integrations_enabled=False),session_factory=sf,registry=reg,services=ToolServices())
                with patch("app.tools.federated.invoke_tool",new=AsyncMock(return_value=ToolExecutionResult(status=ObservationStatus.SUCCEEDED,output={"results":[{"path":"C:/test.pdf","filename":"test.pdf"}]}))) as call:
                    result=await FederatedSearchTool().execute(FederatedInput(query="test",sources=["files","gmail"]),ctx)
                    self.assertEqual(result.searched,1)
                    self.assertEqual(result.skipped,2)
                    self.assertEqual(result.total_returned,1)
                    self.assertEqual(call.await_count,1)
                    obs=observe(tool_cls=FederatedSearchTool,result=ToolExecutionResult(status=ObservationStatus.SUCCEEDED,output=result.model_dump()))
                    self.assertEqual(verify(tool_cls=FederatedSearchTool,observation=obs).status,VerificationStatus.UNVERIFIED)
            finally:
                await engine.dispose()
