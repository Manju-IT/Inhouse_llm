from unittest import TestCase
from unittest.mock import patch
from app.desktop.visual_action import read_counter
from app.desktop.ocr import TextRegion
from app.desktop.action_selection import ActionRequest
from test_agent_phase8d import setup_service, capture, ocr, BOX, win


def counter(n, confidence=96):
    return TextRegion(1, f'Click count: {n}', (100,100,200,125), confidence, confidence)


class OutcomeTests(TestCase):
    def test_counter_requires_unique_confident_observation(self):
        self.assertEqual(read_counter(ocr(counter(0))), 0)
        self.assertIsNone(read_counter(ocr(counter(1),counter(2))))
        self.assertIsNone(read_counter(ocr(counter(1,70))))
        self.assertIsNone(read_counter(ocr(counter(1),truncated=True)))

    def test_delayed_and_unexpected_outcomes_never_repeat_click(self):
        for values, expected in [([0,1],True),([2],False),([0,0,0],False)]:
            with self.subTest(values=values):
                svc=setup_service()
                label=TextRegion(0,'Run Probe',BOX,96,96)
                svc.ocr.recognize.return_value=ocr(label)
                with patch('app.desktop.visual_action.verify_pointer_target'), patch('app.desktop.visual_action.assert_action_live'), patch('app.desktop.visual_action.sleep'), patch('app.desktop.visual_action._module_process',return_value=True), patch('app.desktop.visual_action.send_single_click') as click:
                    proposal=svc.prepare(win(22,'PersonalOS Visual Probe','python.exe'),ActionRequest(action='click',strategy='visual',label='Run Probe'))
                    svc.ocr.recognize.side_effect=[ocr(label),ocr(counter(0)),*[ocr(counter(v)) for v in values]]
                    svc._capture.side_effect=[capture(),capture(),*[capture(full_change=True) for _ in values]]
                    result=svc.execute(proposal)
                    self.assertEqual(result.verified,expected)
                    click.assert_called_once()
