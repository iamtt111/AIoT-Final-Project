from datetime import datetime, timedelta, timezone

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class Phase2MigrationTests(TransactionTestCase):
    def test_existing_synthetic_records_are_preserved(self):
        executor = MigrationExecutor(connection)
        executor.migrate([("weather_data", "0001_initial")])
        old_apps = executor.loader.project_state([("weather_data", "0001_initial")]).apps
        user = old_apps.get_model("auth", "User").objects.create(username="migration_sample")
        itinerary = old_apps.get_model("weather_data", "Itinerary").objects.create(user_id=user.pk, name="sample")
        start = datetime(2026, 10, 21, tzinfo=timezone.utc)
        segment = old_apps.get_model("weather_data", "ItinerarySegment").objects.create(itinerary_id=itinerary.pk, place_name="臺中市南區", start_time=start, end_time=start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        snapshot = old_apps.get_model("weather_data", "EnvironmentalSnapshot").objects.create(segment_id=segment.pk, source_name="sample", source_type="example", data_kind="forecast", published_at=start, fetched_at=start, valid_from=start, valid_until=start + timedelta(hours=1), spatial_reference="township", values={"aqi": None}, quality={"air": "missing"}, synthetic=True)
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        new_apps = executor.loader.project_state().apps
        updated_segment = new_apps.get_model("weather_data", "ItinerarySegment").objects.get(pk=segment.pk)
        updated_snapshot = new_apps.get_model("weather_data", "EnvironmentalSnapshot").objects.get(pk=snapshot.pk)
        self.assertEqual(updated_segment.place_name, "臺中市南區")
        self.assertIsNone(updated_segment.latitude)
        self.assertTrue(updated_snapshot.synthetic)
        self.assertEqual(updated_snapshot.values, {"aqi": None})
        self.assertIsNone(updated_snapshot.major_pollutant)
