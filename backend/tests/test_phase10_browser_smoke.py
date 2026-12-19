"""Opt-in integration smoke: set PERSONALOS_TEST_CHROMIUM to installed browser path."""
import os
import tempfile
import unittest
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from playwright.async_api import async_playwright
from app.browser.manager import BrowserSessionManager, _ProbeResult
from app.config import Settings
from app.database.models import BrowserSession
from app.tools.browser.workflow import BrowserVisitTool, VisitInput
from app.tools.browser.observation import BrowserObserveTool, _ObserveInput
from app.tools.browser.tabs import BrowserListTabsTool, _ListTabsInput

@unittest.skipUnless(os.environ.get("PERSONALOS_TEST_CHROMIUM"), "Opt-in real Chromium test")
class ChromiumSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_close_and_reopen(self):
        async def serve(reader, writer):
            await reader.read(16384)
            body=b'<html><head><title>PersonalOS Test</title></head><body><h1>Real observation</h1><input type="search" aria-label="Search"></body></html>'
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\nContent-Length: "+str(len(body)).encode()+b"\r\n\r\n"+body)
            await writer.drain()
            writer.close()
            await writer.wait_closed()
        server=await asyncio.start_server(serve, "127.0.0.1", 0)
        url=f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/"
        with tempfile.TemporaryDirectory() as tmp:
            engine=create_async_engine("sqlite+aiosqlite:///:memory:")
            async with engine.begin() as conn:
                await conn.run_sync(BrowserSession.__table__.create)
            factory=async_sessionmaker(engine,expire_on_commit=False)
            mgr=BrowserSessionManager(session_factory=factory,settings=Settings(data_dir=Path(tmp),browser_headless=True,enable_browser_automation=True))
            mgr.probe=AsyncMock(return_value=_ProbeResult(available=True,reason=None,browser_version="test"))
            # Use the host's installed Chromium instead of a Playwright download.
            class Starter:
                async def start(self):
                    pw=await async_playwright().start()
                    original=pw.chromium.launch_persistent_context
                    async def launch(**kwargs):
                        return await original(executable_path=os.environ["PERSONALOS_TEST_CHROMIUM"],**kwargs)
                    return SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch),stop=pw.stop)
            ctx=SimpleNamespace(settings=mgr.settings,services=SimpleNamespace(browser_manager=mgr))
            try:
                with patch("app.browser.manager.async_playwright",return_value=Starter()):
                    first=await BrowserVisitTool().execute(VisitInput(url=url,inspect_search=True),ctx)
                    self.assertTrue(first.search_field_found)
                    self.assertIn("Real observation",first.observation.visible_text)
                    tabs=await BrowserListTabsTool().execute(_ListTabsInput(),ctx)
                    self.assertEqual(tabs.total,1)
                    page=await BrowserObserveTool().execute(_ObserveInput(),ctx)
                    self.assertEqual(page.title,"PersonalOS Test")
                    old_session=mgr.session_public_id()
                    await mgr._context.close()  # simulate user closing browser
                    self.assertFalse(mgr.is_running())
                    self.assertEqual((await BrowserListTabsTool().execute(_ListTabsInput(),ctx)).total,0)
                    second=await BrowserVisitTool().execute(VisitInput(url=url),ctx)
                    self.assertNotEqual(mgr.session_public_id(),old_session)
                    self.assertIn("Real observation",second.observation.visible_text)
            finally:
                await mgr.close()
                await engine.dispose()
                server.close()
                await server.wait_closed()
