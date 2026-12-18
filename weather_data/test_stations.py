from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from .stations import Station, select_station, stations_from_aqi, township_reference


class StationSelectionTests(SimpleTestCase):
    def test_representative_point_requires_matching_and_consistent_data(self):
        row = {"county": "臺中市", "township": "南區", "latitude": 24.1, "longitude": 120.6}
        self.assertEqual(township_reference([row], "臺中市", "南區"), (24.1, 120.6))
        self.assertIsNone(township_reference([row], "臺中市", "北區"))
        self.assertIsNone(township_reference([row, row | {"latitude": 24.2}], "臺中市", "南區"))

    def test_converts_valid_source_records_without_filling_missing_aqi(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        rows = [{"siteid": "1", "sitename": "測站", "latitude": 24.1, "longitude": 120.6, "published_at": now, "aqi": None}]
        stations = stations_from_aqi(rows)
        self.assertEqual(len(stations), 1)
        self.assertIsNone(stations[0].aqi)

    def test_township_reference_and_unknown_distance_limit(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        stations = [Station("1", "忠明", 24.151958, 120.641092, now, 42), Station("2", "彰化", 24.066, 120.541519, now, 50)]
        selected = select_station(stations, latitude=24.151958, longitude=120.641092, reference_type="township", reference_source="fixture", now=now, max_age=timedelta(hours=1), max_distance_km=None)
        self.assertIsNotNone(selected)
        assert selected is not None
        self.assertEqual(selected.station.station_id, "1")
        self.assertEqual(selected.distance_km, 0)
        self.assertEqual(len(selected.limitations), 3)

    def test_missing_reference_or_freshness_is_unavailable(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        stations = [Station("1", "test", 24.1, 120.6, now, 42)]
        self.assertIsNone(select_station(stations, latitude=None, longitude=None, reference_type="township", reference_source="fixture", now=now, max_age=timedelta(hours=1), max_distance_km=10))
        self.assertIsNone(select_station(stations, latitude=24.1, longitude=120.6, reference_type="user", reference_source="user", now=now, max_age=None, max_distance_km=10))

    def test_stale_and_missing_measurements_are_not_selected(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        stations = [Station("stale", "old", 24.1, 120.6, now - timedelta(hours=2), 42), Station("missing", "missing", 24.1, 120.6, now, None)]
        self.assertIsNone(select_station(stations, latitude=24.1, longitude=120.6, reference_type="user", reference_source="user", now=now, max_age=timedelta(hours=1), max_distance_km=10))

    def test_distance_limit_is_disclosed(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        stations = [Station("1", "測站", 24.0, 120.5, now, 42)]
        selected = select_station(stations, latitude=24.1, longitude=120.6, reference_type="user", reference_source="user", now=now, max_age=timedelta(hours=1), max_distance_km=1)
        assert selected is not None
        self.assertIn("測站距離超出已設定的適用條件", selected.limitations)
