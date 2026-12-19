from copy import deepcopy
from typing import Any

from django.test import SimpleTestCase

from .feedback_forms import FeedbackForm
from .preferences import PREFERENCE_CHOICES, PreferenceOptionsForm
from .recommendations import preference_note


class DetailedPreferencesTests(SimpleTestCase):
    def test_new_and_existing_choices_work_in_both_forms(self):
        choices = {"rain_tolerance": "umbrella", "sun_protection_priority": "sunscreen", "air_quality_sensitivity": "mask", "thermal_preference": "very_cold"}
        self.assertTrue(PreferenceOptionsForm(choices).is_valid())
        form = FeedbackForm({**choices, "weather_match": "match", "usefulness": "useful", "version": 0})
        self.assertTrue(form.is_valid(), form.errors)
        for key, options in PREFERENCE_CHOICES.items():
            self.assertIn("normal", dict(options))
            self.assertGreaterEqual(len(options), 4, key)

    def test_legacy_values_remain_selectable_only_when_from_saved_preferences(self):
        values = {"rain_tolerance": "old custom", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"}
        self.assertFalse(PreferenceOptionsForm(values).is_valid())
        self.assertTrue(PreferenceOptionsForm(values, legacy_values=values).is_valid())
        self.assertIn("舊版偏好：old custom", str(PreferenceOptionsForm(initial=values, legacy_values=values)))

    def test_notes_only_with_available_rule_and_new_template(self):
        evidence: dict[str, Any] = {"template_version": "3", "result": {"status": "available", "code": "uv-protection", "aspect": "uv"}, "subject": {"preference_values": {"sun_protection_priority": "sunscreen"}}}
        self.assertEqual(preference_note(evidence), "可依個人偏好準備防曬乳")
        old = deepcopy(evidence)
        old["template_version"] = "2"
        self.assertIsNone(preference_note(old))
        unavailable = deepcopy(evidence)
        unavailable["result"]["status"] = "unavailable"
        self.assertIsNone(preference_note(unavailable))
        legacy = deepcopy(evidence)
        legacy["template_version"] = "1"
        legacy["subject"]["preference_values"]["sun_protection_priority"] = "high"
        self.assertIsNone(preference_note(legacy))

    def test_detailed_notes_keep_existing_safety_recommendations_separate(self):
        evidence: dict[str, Any] = {"template_version": "3", "result": {"status": "available", "code": "uv-protection", "aspect": "uv"}, "subject": {"preference_values": {}}}
        for value in ("sunscreen", "shade", "combined"):
            evidence["subject"]["preference_values"] = {"sun_protection_priority": value}
            self.assertTrue(preference_note(evidence))
        evidence["result"] = {"status": "available", "code": "unhealthy", "aspect": "air"}
        for value in ("mask", "indoor"):
            evidence["subject"]["preference_values"] = {"air_quality_sensitivity": value}
            self.assertTrue(preference_note(evidence))
