import json
from pathlib import Path

from django.test import SimpleTestCase

from .rule_engine import evaluate, unsupported


class EvaluationScenariosTests(SimpleTestCase):
    def test_references_match_versioned_rules(self):
        path = Path(__file__).resolve().parent.parent / "evaluation" / "scenarios.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], "1")
        self.assertEqual(len({case["id"] for case in data["scenarios"]}), len(data["scenarios"]))
        for case in data["scenarios"]:
            for station in case["stations"]:
                with self.subTest(case=case["id"], station=station["place"]):
                    for aspect, rule, field in (("uv", "uv-protection", "uv"), ("air", "aqi-category", "aqi")):
                        actual = evaluate(rule, "1", station[field], pollutant=station["pollutant"])
                        self.assertEqual(actual.get("code", actual["status"]), station["expected"][aspect])
                    for aspect in ("rain", "thermal"):
                        self.assertEqual(unsupported(aspect)["status"], station["expected"][aspect])
