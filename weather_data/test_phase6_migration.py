from datetime import datetime, timedelta, timezone

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class Phase6MigrationTests(TransactionTestCase):
    def test_existing_data_survives_upgrade(self):
        old = [("weather_data", "0006_rawstationobservation")]
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        apps = executor.loader.project_state(old).apps
        user = apps.get_model("auth", "User").objects.create(username="phase6-migration")
        trip = apps.get_model("weather_data", "Itinerary").objects.create(user_id=user.pk, name="old")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = apps.get_model("weather_data", "ItinerarySegment").objects.create(itinerary_id=trip.pk, place_name="old place", start_time=now, end_time=now + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        pref = apps.get_model("weather_data", "PreferenceVersion").objects.create(user_id=user.pk, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        decision = apps.get_model("weather_data", "SegmentDecision").objects.create(segment_id=segment.pk, preference_id=pref.pk, rule_id="old", rule_version="1", evidence={"value": 42})
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        apps = executor.loader.project_state().apps
        saved = apps.get_model("weather_data", "SegmentDecision").objects.get(pk=decision.pk)
        self.assertEqual(saved.evidence, {"value": 42})
        self.assertEqual(saved.segment.itinerary.name, "old")
        self.assertEqual(saved.preference.version, 1)
