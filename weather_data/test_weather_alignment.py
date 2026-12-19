from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from .models import ItinerarySegment
from .weather_alignment import weather_snapshots


class WeatherAlignmentTests(SimpleTestCase):
    def test_partial_forecast_is_view_only_and_preserves_original_interval(self):
        start = datetime(2026, 12, 18, 23, tzinfo=timezone.utc)
        segment = ItinerarySegment(county="臺中市", township="南區", start_time=start, end_time=start + timedelta(hours=4))
        row = {"county": "臺中市", "township": "南區", "element": "3小時降雨機率", "published_at": start,
               "valid_from": start, "valid_until": start + timedelta(hours=2),
               "time": {"ElementValue": [{"ProbabilityOfPrecipitation": "35"}]}}
        partial = weather_snapshots(segment, [row], source_type="fixture", fetched_at=start, max_age=timedelta(hours=1), allow_partial=True)
        self.assertEqual(len(partial), 1)
        self.assertEqual(partial[0].quality["rain"], "unavailable")
        self.assertEqual(partial[0].valid_until, row["valid_until"])
        self.assertIn("僅涵蓋行程部分時段", partial[0].limitations)
        self.assertEqual(weather_snapshots(segment, [row], source_type="fixture", fetched_at=start, max_age=timedelta(hours=1)), [])

    def test_matches_only_full_interval_and_selected_township(self):
        start = datetime(2026, 12, 18, 23, tzinfo=timezone.utc)
        segment = ItinerarySegment(county="臺中市", township="南區", start_time=start, end_time=start + timedelta(hours=2))
        row = {"county": "臺中市", "township": "南區", "element": "12小時降雨機率", "published_at": start,
               "valid_from": start - timedelta(hours=1), "valid_until": start + timedelta(hours=3),
               "time": {"ElementValue": [{"ProbabilityOfPrecipitation": "35"}]}}
        rows = [row, row | {"township": "北區"}, row | {"valid_until": start + timedelta(hours=1)},
                row | {"valid_from": None, "valid_until": None},
                row | {"time": {"ElementValue": [{"ProbabilityOfPrecipitation": ""}]}}]
        snapshots = weather_snapshots(segment, rows, source_type="fixture", fetched_at=start, max_age=timedelta(hours=1))
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].values, {"precipitation_probability": 35})
        self.assertEqual(snapshots[0].quality["air"], "missing")
        self.assertEqual(snapshots[0].quality["rain"], "available")
        self.assertFalse(snapshots[0].synthetic)

    def test_invalid_or_missing_values_do_not_become_zero(self):
        start = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment(county="臺中市", township="南區", start_time=start, end_time=start + timedelta(hours=1))
        row = {"county": "臺中市", "township": "南區", "element": "紫外線指數", "published_at": start,
               "valid_from": start, "valid_until": start + timedelta(hours=2), "time": {"ElementValue": [{"UVIndex": "-1"}]}}
        self.assertEqual(weather_snapshots(segment, [row], source_type="fixture", fetched_at=start, max_age=timedelta(hours=1)), [])

    def test_unknown_freshness_is_not_treated_as_available(self):
        start = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment(county="臺中市", township="南區", start_time=start, end_time=start + timedelta(hours=1))
        row = {"county": "臺中市", "township": "南區", "element": "紫外線指數", "published_at": start,
               "valid_from": start, "valid_until": start + timedelta(hours=2), "time": {"ElementValue": [{"UVIndex": "5"}]}}
        self.assertEqual(weather_snapshots(segment, [row], source_type="fixture", fetched_at=start), [])
