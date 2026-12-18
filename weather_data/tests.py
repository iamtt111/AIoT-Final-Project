from datetime import timedelta
import os
import subprocess
import sys

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from .models import EnvironmentalSnapshot, Itinerary, ItinerarySegment, PreferenceVersion, SegmentDecision
from .sample import process_sample


class DataContractTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="synthetic")
        self.itinerary = Itinerary.objects.create(user=self.user, name="synthetic")
        self.start = timezone.now()
        self.segment = ItinerarySegment.objects.create(itinerary=self.itinerary, place_name="臺中市南區", start_time=self.start, end_time=self.start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")

    def test_invalid_segment_time(self):
        self.segment.end_time = self.start
        with self.assertRaises(ValidationError):
            self.segment.full_clean()

    def test_missing_field_and_wrong_type(self):
        self.segment.place_name = ""
        with self.assertRaises(ValidationError) as error:
            self.segment.full_clean()
        self.assertIn("place_name", error.exception.message_dict)
        self.segment.place_name = "test"
        self.segment.start_time = "not-a-date"
        with self.assertRaises(ValidationError) as error:
            self.segment.full_clean()
        self.assertIn("start_time", error.exception.message_dict)

    def test_sample_pipeline_preserves_missing_air(self):
        result = process_sample()
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["quality"]["air"], "missing")
        self.assertIsNone(result["values"]["aqi"])
        self.assertEqual(result["values"]["temperature"], 25)

    def test_missing_secret_is_reported(self):
        env = os.environ.copy()
        env.pop("DJANGO_SECRET_KEY", None)
        env["PYTHON_DOTENV_DISABLED"] = "1"
        env["UNRELATED_PRIVATE_VALUE"] = "sensitive-test-value"
        result = subprocess.run([sys.executable, "manage.py", "check"], env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", result.stderr)
        self.assertNotIn("sensitive-test-value", result.stdout + result.stderr)

    def test_snapshot_rejects_invalid_kind_and_quality(self):
        snapshot = EnvironmentalSnapshot(segment=self.segment, source_name="example", source_type="example", data_kind="invalid", published_at=self.start, fetched_at=self.start, valid_from=self.start, valid_until=self.start + timedelta(hours=1), spatial_reference="township", values={"temperature": "bad"}, quality={"air": "missing"})
        with self.assertRaises(ValidationError) as error:
            snapshot.full_clean()
        self.assertTrue({"data_kind", "quality", "values"}.issubset(error.exception.message_dict))

    def test_preference_requires_fields_and_integer_version(self):
        preference = PreferenceVersion(user=self.user, version="invalid", rain_tolerance="", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        with self.assertRaises(ValidationError) as error:
            preference.full_clean()
        self.assertTrue({"version", "rain_tolerance"}.issubset(error.exception.message_dict))

    def test_cross_segment_snapshot_is_rejected(self):
        preference = PreferenceVersion.objects.create(user=self.user, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        other = ItinerarySegment.objects.create(itinerary=self.itinerary, place_name="彰化市", start_time=self.start, end_time=self.start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        snapshot = EnvironmentalSnapshot.objects.create(segment=other, source_name="synthetic", source_type="example", data_kind="forecast", published_at=self.start, fetched_at=self.start, valid_from=self.start, valid_until=self.start + timedelta(hours=2), spatial_reference="township", values={}, quality={})
        decision = SegmentDecision.objects.create(segment=self.segment, preference=preference, rule_id="synthetic", rule_version="example", evidence={"synthetic": True}, limitations=["example"])
        with self.assertRaises(ValidationError):
            decision.snapshots.add(snapshot)

    def test_synthetic_snapshot_and_decision_round_trip(self):
        preference = PreferenceVersion.objects.create(user=self.user, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        snapshot = EnvironmentalSnapshot.objects.create(segment=self.segment, source_name="synthetic", source_type="example", data_kind="forecast", published_at=self.start, fetched_at=self.start, valid_from=self.start, valid_until=self.start + timedelta(hours=2), spatial_reference="township", values={"temperature": 25, "aqi": None}, quality={"rain": "available", "uv": "missing", "air": "missing", "thermal": "available"})
        decision = SegmentDecision.objects.create(segment=self.segment, preference=preference, rule_id="synthetic", rule_version="example", evidence={"synthetic": True}, limitations=["空品缺漏"])
        decision.snapshots.add(snapshot)
        stored = SegmentDecision.objects.get(pk=decision.pk)
        self.assertEqual(stored.snapshots.get().values["temperature"], 25)
        self.assertIsNone(stored.snapshots.get().values["aqi"])
        self.assertEqual(stored.limitations, ["空品缺漏"])
