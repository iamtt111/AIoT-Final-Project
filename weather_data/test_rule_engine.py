from django.test import SimpleTestCase

from .rule_engine import UnknownRule, evaluate, get_rule, unsupported


class RuleEngineTests(SimpleTestCase):
    def test_uv_threshold_and_invalid_values(self):
        self.assertEqual(evaluate("uv-protection", "1", 2.9)["priority"], "information")
        self.assertEqual(evaluate("uv-protection", "1", 3)["priority"], "protection")
        for value in (None, True, float("nan"), -1):
            self.assertEqual(evaluate("uv-protection", "1", value)["status"], "unavailable")

    def test_aqi_boundaries_and_pollutant(self):
        for value, category in ((0, "good"), (50, "good"), (51, "moderate"), (100, "moderate"), (101, "sensitive"), (150, "sensitive"), (151, "unhealthy"), (200, "unhealthy"), (201, "very-unhealthy"), (300, "very-unhealthy"), (301, "hazardous"), (500, "hazardous")):
            self.assertEqual(evaluate("aqi-category", "1", value, pollutant="PM2.5")["code"], category)
        self.assertIsNone(evaluate("aqi-category", "1", 55)["pollutant"])
        self.assertEqual(evaluate("aqi-category", "1", 501)["status"], "unavailable")
        self.assertEqual(evaluate("aqi-category", "1", 51.5)["status"], "unavailable")

    def test_version_and_unconfirmed_aspects(self):
        self.assertTrue(get_rule("uv-protection", "1").source.startswith("https://"))
        with self.assertRaises(UnknownRule):
            get_rule("uv-protection", "2")
        for aspect in ("rain", "thermal"):
            self.assertEqual(unsupported(aspect)["status"], "unavailable")
