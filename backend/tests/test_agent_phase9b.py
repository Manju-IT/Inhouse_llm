import unittest
from app.agent.browser_route import browser_plan
from app.llm.ollama import OllamaProvider
from app.llm.contracts import ChatRequest, ChatMessage

class HybridTests(unittest.TestCase):
    def test_visit(self):
        p=browser_plan('Open https://www.wikipedia.org and inspect the search field.')
        self.assertEqual(p.steps[0].tool_input, {'url':'https://www.wikipedia.org','inspect_search':True})
    def test_generic(self):
        self.assertEqual(browser_plan('Open https://example.org and read the page.').steps[0].tool_id,'browser.visit_and_observe')
    def test_reject_extra(self):
        self.assertIsNone(browser_plan('Open https://example.org and delete files'))
    def test_credentials(self):
        from app.browser.urls import validate_url
        plan = browser_plan('Open https://user:pass@example.org')
        with self.assertRaises(ValueError):
            validate_url(plan.steps[0].tool_input['url'])
    def test_cpu(self):
        p=OllamaProvider(base_url='http://127.0.0.1:11434',client=None,timeout_seconds=120)
        p.cpu_only=True
        r=ChatRequest(model='qwen3.5:4b',messages=[ChatMessage(role='user',content='OK')],context_length=2048,keep_alive='30m')
        self.assertEqual(p._build_chat_body(r,stream=True)['options']['num_gpu'],0)
