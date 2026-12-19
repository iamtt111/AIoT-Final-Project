from datetime import date, datetime, timedelta, timezone

from django.test import SimpleTestCase

from .air_alignment import air_forecast_snapshots
from .models import ItinerarySegment


class AirForecastAlignmentTests(SimpleTestCase):
    def test_matches_local_period_and_region_without_filling_missing_fourth_day(self):
        # 02:00 UTC = 10:00 Asia/Taipei
        start = datetime(2026, 12, 19, 2, tzinfo=timezone.utc)
        segment = ItinerarySegment(start_time=start, end_time=start + timedelta(hours=1))
        row = {"area": "中部", "forecast_date": date(2026, 12, 19), "timeperiod": "上午",
               "published_at": start - timedelta(hours=4), "aqi": 55, "majorpollutant": "PM2.5"}
        rows = [row, row | {"area": "北部"}, row | {"timeperiod": "下午"}]
        snapshots = air_forecast_snapshots(segment, rows, region="中部", fetched_at=start, max_age=timedelta(hours=6))
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots[0].major_pollutant, "PM2.5")
        self.assertEqual(snapshots[0].quality["air"], "spatially-coarse")
        segment.start_time = start + timedelta(days=3)
        segment.end_time = segment.start_time + timedelta(hours=1)
        self.assertEqual(air_forecast_snapshots(segment, rows, region="中部", fetched_at=start, max_age=timedelta(hours=6)), [])

    def test_partial_period_and_unknown_area_are_unavailable(self):
        start = datetime(2026, 12, 19, 3, tzinfo=timezone.utc)
        segment = ItinerarySegment(start_time=start, end_time=start + timedelta(hours=2))
        row = {"area": "中部", "forecast_date": date(2026, 12, 19), "timeperiod": "上午",
               "published_at": start - timedelta(hours=4), "aqi": 55, "majorpollutant": ""}
        self.assertEqual(air_forecast_snapshots(segment, [row], region="中部", fetched_at=start, max_age=timedelta(hours=6)), [])
        self.assertEqual(air_forecast_snapshots(segment, [row], region=None, fetched_at=start, max_age=timedelta(hours=6)), [])
        self.assertEqual(air_forecast_snapshots(segment, [row], region="中部", fetched_at=start), [])
        partial = air_forecast_snapshots(segment, [row], region="中部", fetched_at=start, max_age=timedelta(hours=6), allow_partial=True)
        self.assertEqual(len(partial), 1)
        self.assertEqual(partial[0].quality["air"], "unavailable")
        self.assertIn("僅涵蓋行程部分時段", partial[0].limitations)
