from datetime import datetime, timedelta, timezone

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class Phase4MigrationTests(TransactionTestCase):
    def test_existing_records_are_preserved_and_no_preference_is_automatically_selected(self):
        old = [("weather_data", "0003_alter_segmentdecision_limitations")]
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        user = apps.get_model("auth", "User").objects.create(username="phase4-migration")
        trip = apps.get_model("weather_data", "Itinerary").objects.create(user_id=user.pk, name="sample")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = apps.get_model("weather_data", "ItinerarySegment").objects.create(itinerary_id=trip.pk, place_name="old", start_time=now, end_time=now + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        pref = apps.get_model("weather_data", "PreferenceVersion").objects.create(user_id=user.pk, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        snap = apps.get_model("weather_data", "EnvironmentalSnapshot").objects.create(segment_id=segment.pk, source_name="sample", source_type="sample", data_kind="forecast", published_at=now, fetched_at=now, valid_from=now, valid_until=now + timedelta(hours=1), spatial_reference="test", values={"aqi": 42}, quality={"air": "available"})
        decision = apps.get_model("weather_data", "SegmentDecision").objects.create(segment_id=segment.pk, preference_id=pref.pk, rule_id="sample", rule_version="1", evidence={"sample": True})
        decision.snapshots.add(snap)
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        apps = executor.loader.project_state().apps
        saved = apps.get_model("weather_data", "SegmentDecision").objects.get(pk=decision.pk)
        self.assertEqual(saved.preference_id, pref.pk)
        self.assertEqual(saved.evidence, {"sample": True})
        self.assertEqual(saved.snapshots.get().values, {"aqi": 42})
        self.assertEqual(saved.segment.place_name, "old")
        self.assertTrue(saved.segment.is_current)
        self.assertIsNone(saved.segment.position_accuracy_m)
        self.assertFalse(apps.get_model("weather_data", "CurrentPreference").objects.filter(user_id=user.pk).exists())
