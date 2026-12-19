from django.test import SimpleTestCase

from .evaluation_metrics import proportion, summarize


class EvaluationMetricsTests(SimpleTestCase):
    def test_counts_and_failure_are_reported_separately(self):
        result = summarize([
            {"success": True, "elapsed_ms": 100, "required_reminders": ["uv", "air"],
             "shown_reminders": ["uv"], "required_limitations": ["stale"], "shown_limitations": []},
            {"success": False, "elapsed_ms": 300},
        ])
        self.assertEqual(result["omission_rate"], {"numerator": 1, "denominator": 2, "value": 0.5})
        self.assertEqual(result["disclosure_rate"]["value"], 0)
        self.assertEqual(result["failure_rate"]["value"], 0.5)
        self.assertEqual(result["mean_response_ms"], 200)

    def test_absent_data_is_not_a_zero_rate(self):
        result = summarize([])
        self.assertIsNone(result["omission_rate"]["value"])
        self.assertIsNone(result["failure_rate"]["value"])
        self.assertIsNone(result["mean_response_ms"])

    def test_rejects_invalid_measurements(self):
        with self.assertRaises(ValueError):
            proportion(2, 1)
        with self.assertRaises(ValueError):
            summarize([{"success": True, "elapsed_ms": -1}])
        with self.assertRaises(ValueError):
            summarize([{"success": True, "required_reminders": "uv"}])
