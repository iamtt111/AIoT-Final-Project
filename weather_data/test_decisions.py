from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .decision_inputs import InputPolicy
from .decisions import decide_segment, replay
from .models import EnvironmentalSnapshot, Itinerary, ItinerarySegment, PreferenceVersion, SegmentDecision
from .rule_engine import UnknownRule
from .recommendations import present
from .preferences import PreferenceOptionsForm


class DecisionPersistenceTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="decisions")
        trip = Itinerary.objects.create(user=user, name="行程")
        self.at = datetime(2026, 12, 18, tzinfo=timezone.utc)
        self.segment = ItinerarySegment.objects.create(itinerary=trip, place_name="南區", county="臺中市", township="南區", start_time=self.at, end_time=self.at + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        self.preference = PreferenceVersion.objects.create(user=user, version=1, rain_tolerance="normal", sun_protection_priority="none", air_quality_sensitivity="normal", thermal_preference="normal")
        self.snapshot = EnvironmentalSnapshot.objects.create(segment=self.segment, source_name="中央氣象署", source_type="cwa:臺中市:week", data_kind="forecast", published_at=self.at, fetched_at=self.at, valid_from=self.at, valid_until=self.at + timedelta(hours=2), spatial_reference="臺中市南區", values={"uv_index": 3}, quality={"rain": "missing", "uv": "available", "air": "missing", "thermal": "missing"})

    def run_decisions(self):
        return decide_segment(self.segment, self.preference, [self.snapshot], at=self.at, policy=InputPolicy(timedelta(hours=1)))

    def test_replay_uses_copied_evidence_and_preference_cannot_remove_protection(self):
        decisions = self.run_decisions()
        self.assertEqual(len(decisions), 4)
        uv = next(item for item in decisions if item.rule_id == "uv-protection")
        self.assertEqual(uv.evidence["result"]["priority"], "protection")
        self.snapshot.values = {"uv_index": 0}
        self.snapshot.save()
        self.preference.sun_protection_priority = "changed"
        self.preference.save()
        uv.refresh_from_db()
        self.assertEqual(uv.evidence["subject"]["preference_values"]["sun_protection_priority"], "none")
        self.assertEqual(replay(uv), uv.evidence["result"])
        self.assertEqual(uv.evidence["snapshot"]["values"]["uv_index"], 3)
        uv.evidence["rule"]["version"] = "missing"
        with self.assertRaises(UnknownRule):
            replay(uv)

    def test_atomic_rollback_on_later_save_failure(self):
        original = SegmentDecision.save
        count = 0
        def fail_second(instance, *args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise ValueError("forced failure")
            return original(instance, *args, **kwargs)
        with patch.object(SegmentDecision, "save", fail_second), self.assertRaises(ValueError):
            self.run_decisions()
        self.assertEqual(SegmentDecision.objects.count(), 0)

    def test_multi_stop_aggregation_keeps_each_evidence_and_sorts_protection_first(self):
        first = self.run_decisions()
        second_segment = ItinerarySegment.objects.create(itinerary=self.segment.itinerary, place_name="北區", county="臺中市", township="北區", start_time=self.at, end_time=self.at + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        second_snapshot = EnvironmentalSnapshot.objects.create(segment=second_segment, source_name="中央氣象署", source_type="cwa:臺中市:week", data_kind="forecast", published_at=self.at, fetched_at=self.at, valid_from=self.at, valid_until=self.at + timedelta(hours=2), spatial_reference="臺中市北區", values={"uv_index": 3}, quality={"rain": "missing", "uv": "available", "air": "missing", "thermal": "missing"})
        second = decide_segment(second_segment, self.preference, [second_snapshot], at=self.at, policy=InputPolicy(timedelta(hours=1)))
        output = present(first + second)
        self.assertEqual(len(output["reminders"]), 1)
        self.assertEqual(output["reminders"][0]["priority"], "protection")
        self.assertEqual(len(output["reminders"][0]["items"]), 2)
        self.assertEqual({item["snapshot"]["spatial_reference"] for item in output["reminders"][0]["items"]}, {"臺中市南區", "臺中市北區"})
        self.assertEqual(len(output["unavailable"]), 6)

    def test_reminder_priority_and_different_limitations_are_preserved(self):
        uv = next(item for item in self.run_decisions() if item.rule_id == "uv-protection")
        from copy import deepcopy
        informational = deepcopy(uv)
        informational.evidence["result"].update({"code": "uv-below-protection-threshold", "priority": "information"})
        other = deepcopy(uv)
        other.evidence["limitations"] = ["代表性限制不同"]
        result = present([informational, other, uv])
        self.assertEqual([item["priority"] for item in result["reminders"]], ["protection", "protection", "information"])
        self.assertEqual(len(result["reminders"]), 3)

    def test_preference_options_change_only_supplement_not_protection(self):
        self.preference.sun_protection_priority = "high"
        self.preference.save()
        decisions = self.run_decisions()
        output = present(decisions)
        reminder = output["reminders"][0]
        self.assertEqual(reminder["priority"], "protection")
        self.assertIn("請採取防曬措施", reminder["text"])
        self.assertEqual(reminder["items"][0]["preference_note"], "可提前準備遮陽及防曬用品")
        self.preference.sun_protection_priority = "normal"
        self.preference.save()
        self.assertEqual(present(decisions)["reminders"][0]["items"][0]["preference_note"], "可提前準備遮陽及防曬用品")

    def test_legacy_template_version_does_not_gain_new_preference_note(self):
        self.preference.sun_protection_priority = "high"
        decisions = self.run_decisions()
        for decision in decisions:
            decision.evidence["template_version"] = "1"
        self.assertIsNone(present(decisions)["reminders"][0]["items"][0]["preference_note"])


class PreferenceOptionsTests(TestCase):
    def test_choices_are_selectable_and_invalid_values_rejected(self):
        values = {"rain_tolerance": "carry", "sun_protection_priority": "high", "air_quality_sensitivity": "sensitive", "thermal_preference": "cold"}
        self.assertTrue(PreferenceOptionsForm(values).is_valid())
        self.assertFalse(PreferenceOptionsForm(values | {"sun_protection_priority": "unknown"}).is_valid())
