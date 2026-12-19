import unittest
from app.agent.browser_grounding import validate_browser_grounding

class BrowserGroundingTests(unittest.TestCase):
    def setUp(self):
        self.args = {"tab_id":"t", "observation_id":"o", "element_index":0}
        self.history = [{"tool":"browser.observe","status":"succeeded","args":{"tab_id":"t"},
            "output":{"tab_id":"t","observation_id":"o","elements":[{"index":0,"visible":True}]}}]
    def test_valid(self):
        validate_browser_grounding("browser.click",self.args,self.history)
    def test_wrong_tab(self):
        with self.assertRaises(ValueError):
            validate_browser_grounding("browser.click",dict(self.args,tab_id="other"),self.history)
    def test_stale(self):
        self.history.append({"tool":"browser.navigate","status":"failed","args":{"tab_id":"t"},"output":{}})
        with self.assertRaises(ValueError):
            validate_browser_grounding("browser.click",self.args,self.history)
    def test_password(self):
        self.history[0]["output"]["elements"][0]["input_type"]="password"
        with self.assertRaises(ValueError):
            validate_browser_grounding("browser.fill",self.args,self.history)
    def test_unknown_index(self):
        with self.assertRaises(ValueError):
            validate_browser_grounding("browser.click",dict(self.args,element_index=5),self.history)
