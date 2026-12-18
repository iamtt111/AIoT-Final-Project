from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from .models import ItinerarySegment
from .observation_alignment import observation_snapshot


class ObservationAlignmentTests(SimpleTestCase):
    def test_observation_is_for_current_segment_and_discloses_reference(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment(start_time=now - timedelta(minutes=10), end_time=now + timedelta(hours=1))
        rows = [{"siteid": "1", "sitename": "測站", "latitude": 24.1, "longitude": 120.6,
                 "published_at": now - timedelta(minutes=20), "aqi": 42, "pollutant": "PM2.5"}]
        def get_snapshot():
            return observation_snapshot(segment, rows, latitude=24.1, longitude=120.6, reference_type="township", reference_source="氣象署",
                                        now=now, max_age=timedelta(hours=1), max_distance_km=None)
        snapshot = get_snapshot()
        assert snapshot is not None
        self.assertEqual(snapshot.station_id, "1")
        self.assertEqual(snapshot.major_pollutant, "PM2.5")
        self.assertIn("代表點", " ".join(snapshot.limitations))
        self.assertEqual(snapshot.quality["air"], "spatially-coarse")
        segment.start_time = now + timedelta(hours=1)
        segment.end_time = now + timedelta(hours=2)
        self.assertIsNone(get_snapshot())

    def test_unknown_age_or_duplicate_station_is_unavailable(self):
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment(start_time=now - timedelta(minutes=10), end_time=now + timedelta(hours=1))
        row = {"siteid": "1", "sitename": "測站", "latitude": 24.1, "longitude": 120.6, "published_at": now, "aqi": 42}
        def select(records, age):
            return observation_snapshot(segment, records, latitude=24.1, longitude=120.6, reference_type="user", reference_source="使用者",
                                        now=now, max_age=age, max_distance_km=None)
        self.assertIsNone(select([row], None))
        self.assertIsNone(select([row, row], timedelta(hours=1)))
