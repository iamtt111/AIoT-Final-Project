from datetime import date, datetime, timedelta, timezone

from django.test import SimpleTestCase

from .forecast_service import align_forecasts
from .geography import Township
from .models import ItinerarySegment
from .source_service import SourceResult


class ForecastServiceTests(SimpleTestCase):
    def test_air_failure_preserves_weather_for_each_township(self):
        start = datetime(2026, 12, 19, 2, tzinfo=timezone.utc)
        segment = ItinerarySegment(county="臺中市", township="南區", start_time=start, end_time=start + timedelta(hours=1))
        weather_row = {"county": "臺中市", "township": "南區", "element": "12小時降雨機率",
                       "published_at": start - timedelta(hours=1), "valid_from": start, "valid_until": start + timedelta(hours=2),
                       "time": {"ElementValue": [{"ProbabilityOfPrecipitation": "35"}]}}
        weather = SourceResult("cwa", True, [weather_row], None)
        air = SourceResult("moenv", False, None, "來源不可用")
        townships = (Township("臺中市", "南區", "1"), Township("臺中市", "北區", "2"))
        result = align_forecasts(segment, weather=weather, air=air, townships=townships, fetched_at=start,
                                 weather_max_age=timedelta(hours=2), air_max_age=timedelta(hours=2))
        self.assertEqual(result.quality["rain"], "available")
        self.assertEqual(result.quality["air"], "unavailable")
        self.assertEqual(result.snapshots[0].values, {"precipitation_probability": 35})
        segment.township = "北區"
        other = align_forecasts(segment, weather=weather, air=air, townships=townships, fetched_at=start,
                                weather_max_age=timedelta(hours=2), air_max_age=timedelta(hours=2))
        self.assertEqual(other.snapshots, [])

    def test_known_region_forecast_and_unknown_freshness(self):
        start = datetime(2026, 12, 19, 2, tzinfo=timezone.utc)
        segment = ItinerarySegment(county="臺中市", township="南區", start_time=start, end_time=start + timedelta(hours=1))
        row = {"area": "中部", "forecast_date": date(2026, 12, 19), "timeperiod": "上午",
               "published_at": start - timedelta(hours=1), "aqi": 55, "majorpollutant": ""}
        weather = SourceResult("cwa", False, None, "來源不可用")
        air = SourceResult("moenv", True, [row], None)
        townships = (Township("臺中市", "南區", "1"),)
        result = align_forecasts(segment, weather=weather, air=air, townships=townships, fetched_at=start,
                                 weather_max_age=None, air_max_age=timedelta(hours=2))
        self.assertEqual(result.quality["air"], "spatially-coarse")
        self.assertIn("部分來源的新鮮度條件尚未設定", result.limitations)
