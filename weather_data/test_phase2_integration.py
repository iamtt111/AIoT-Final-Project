from datetime import datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from shapely.geometry import Polygon

from .forms import LocationChoiceForm
from .forecast_service import align_forecasts, refresh_forecasts
from .geography import Township, TownshipBoundary
from .models import Itinerary, ItinerarySegment
from unittest.mock import patch
from .official_sources import SourceError, parse_cwa_forecast, parse_forecast
from .snapshots import save_official_snapshot
from .source_service import collect_sources
from .stations import Station, select_station, township_reference


class Phase2IntegrationTests(TestCase):
    def test_weekly_uv_is_aligned_independently_of_short_forecast(self):
        user = get_user_model().objects.create_user(username="weekly-uv")
        trip = Itinerary.objects.create(user=user, name="uv")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=trip, place_name="南區", county="臺中市", township="南區", start_time=now+timedelta(hours=1), end_time=now+timedelta(hours=2), activity_type="walk", outdoor_exposure="outdoor")
        rows = [{"county": "臺中市", "township": "南區", "element": "紫外線指數", "published_at": now, "valid_from": now, "valid_until": now+timedelta(hours=4), "time": {"ElementValue": [{"UVIndex": "5"}]}}]
        result = refresh_forecasts(segment, get_weather=lambda: [], get_weather_week=lambda: rows, get_air=lambda: [], townships=(Township("臺中市", "南區", "1"),), weather_max_age=timedelta(hours=8), air_max_age=timedelta(hours=14), weather_source="cwa:臺中市:short", clock=lambda: now)
        self.assertEqual(len(result.snapshots), 1)
        self.assertEqual(result.snapshots[0].source_type, "cwa:臺中市:week")
        self.assertEqual(result.snapshots[0].values["uv_index"], 5)
        self.assertEqual(result.quality["uv"], "available")

    @patch("weather_data.forecast_service.validate_position", return_value="valid")
    def test_future_segment_shows_latest_station_observation_without_using_it_for_decisions(self, validate):
        user = get_user_model().objects.create_user(username="future-observation")
        trip = Itinerary.objects.create(user=user, name="future")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=trip, place_name="南區", county="臺中市", township="南區", latitude=24.1, longitude=120.6, start_time=now+timedelta(days=1), end_time=now+timedelta(days=1, hours=1), activity_type="walk", outdoor_exposure="outdoor")
        rows = [{"siteid": "1", "sitename": "附近測站", "latitude": 24.1, "longitude": 120.61, "published_at": now-timedelta(minutes=age), "aqi": aqi} for age, aqi in ((60, 20), (5, 42))]
        result = refresh_forecasts(segment, get_weather=lambda: [], get_air=lambda: [], get_observations=lambda: rows, townships=(Township("臺中市", "南區", "1"),), weather_max_age=None, air_max_age=None, weather_source="cwa:臺中市:short", boundaries=(), position_accuracy_m=10, clock=lambda: now, include_unverified=True)
        raw = segment.raw_observations.get()
        self.assertEqual((raw.aqi, raw.published_at), (42, now-timedelta(minutes=5)))
        self.assertEqual(result.snapshots, [])
        self.assertEqual(result.quality["air"], "unavailable")

    @patch("weather_data.forecast_service.validate_position", return_value="valid")
    def test_current_raw_observation_is_saved_without_becoming_decision_input(self, validate):
        user = get_user_model().objects.create_user(username="raw-observation")
        trip = Itinerary.objects.create(user=user, name="test")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=trip, place_name="南區", county="臺中市", township="南區", latitude=24.1, longitude=120.6, start_time=now-timedelta(hours=1), end_time=now+timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        rows = [{"siteid": "1", "sitename": "附近測站", "latitude": 24.1, "longitude": 120.61, "published_at": now-timedelta(minutes=5), "aqi": 42, "pollutant": "PM2.5"}]
        result = refresh_forecasts(segment, get_weather=lambda: [], get_air=lambda: [], get_observations=lambda: rows, townships=(Township("臺中市", "南區", "1"),), weather_max_age=None, air_max_age=None, weather_source="cwa:臺中市:short", boundaries=(), position_accuracy_m=10, clock=lambda: now, include_unverified=True)
        raw = segment.raw_observations.get()
        self.assertEqual((raw.station_id, raw.aqi, raw.published_at, raw.fetched_at), ("1", 42, now-timedelta(minutes=5), now))
        self.assertEqual(result.snapshots, [])
        self.assertEqual(result.quality["air"], "unavailable")

    def test_unverified_forecasts_can_be_shown_but_not_marked_usable(self):
        user = get_user_model().objects.create_user(username="unverified")
        itinerary = Itinerary.objects.create(user=user, name="未確認資料")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=itinerary, place_name="南區", county="臺中市", township="南區", start_time=now + timedelta(days=1, hours=2), end_time=now + timedelta(days=1, hours=3), activity_type="walk", outdoor_exposure="outdoor")
        rows = parse_forecast({"records": [{"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 08:00", "aqi": "55", "majorpollutant": ""}]})
        result = align_forecasts(segment, weather=collect_sources({"weather": lambda: []})["weather"], air=collect_sources({"air": lambda: rows})["air"], townships=(Township("臺中市", "南區", "1"),), fetched_at=now + timedelta(hours=1), weather_max_age=None, air_max_age=None, include_unverified=True)
        self.assertEqual(len(result.snapshots), 1)
        self.assertEqual(result.snapshots[0].quality["air"], "unavailable")
        self.assertIn("新鮮度條件尚未確認", result.snapshots[0].limitations[1])
        self.assertEqual(result.quality["air"], "unavailable")

    def test_multi_stop_forecast_and_missing_fourth_day(self):
        user = get_user_model().objects.create_user(username="multi-stop")
        itinerary = Itinerary.objects.create(user=user, name="多站")
        now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        towns = (Township("臺中市", "南區", "1"), Township("臺中市", "北區", "2"))
        air_rows = parse_forecast({"records": [{"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 08:00", "aqi": "55", "majorpollutant": ""}]})
        def no_weather():
            raise SourceError("weather unavailable")

        results = []
        for name, offset in (("南區", 1), ("北區", 4)):
            start = now + timedelta(days=offset, hours=2)
            segment = ItinerarySegment.objects.create(itinerary=itinerary, place_name=name, county="臺中市", township=name,
                                                       start_time=start, end_time=start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
            result = refresh_forecasts(segment, get_weather=no_weather, get_air=lambda: air_rows, townships=towns,
                                       clock=lambda: now, weather_max_age=timedelta(days=1), air_max_age=timedelta(days=1),
                                       weather_source="cwa:臺中市:short")
            results.append((segment, result))
        self.assertEqual(results[0][1].quality["air"], "spatially-coarse")
        self.assertEqual(results[0][0].snapshots.count(), 1)
        self.assertEqual(results[1][1].quality["air"], "unavailable")
        self.assertEqual(results[1][0].snapshots.count(), 0)

    def test_select_reference_align_preserve_and_handle_partial_failure(self):
        towns = (Township("臺中市", "南區", "1"), Township("臺中市", "北區", "2"))
        form = LocationChoiceForm({"county": "臺中市", "township": "南區"}, townships=towns)
        self.assertTrue(form.is_valid())
        user = get_user_model().objects.create_user(username="phase2-integration")
        itinerary = Itinerary.objects.create(user=user, name="多站")
        start = datetime(2026, 12, 19, 1, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=itinerary, place_name="臺中市南區", county="臺中市", township="南區",
                                                  start_time=start, end_time=start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        cwa = {"cwaopendata": {"Dataset": {"DatasetInfo": {"IssueTime": "2026-12-19T08:00:00+08:00"},
                "Locations": {"LocationsName": "臺中市", "Location": [{"LocationName": "南區", "Latitude": "24.1", "Longitude": "120.6",
                "WeatherElement": [{"ElementName": "平均溫度", "Time": [{"StartTime": "2026-12-19T08:00:00+08:00",
                "EndTime": "2026-12-19T12:00:00+08:00", "ElementValue": {"Temperature": "22"}}]}]}]}}}}
        air = {"records": [{"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "上午", "publishtime": "2026-12-19 08:00",
                            "aqi": "55", "majorpollutant": "PM2.5"}]}
        sources = collect_sources({"weather": lambda: parse_cwa_forecast(cwa), "air": lambda: parse_forecast(air)})
        weather_records = sources["weather"].records
        assert isinstance(weather_records, list)
        ref = township_reference(weather_records, "臺中市", "南區")
        assert ref is not None
        selection = select_station([Station("1", "測站", *ref, start, 40)], latitude=ref[0], longitude=ref[1], reference_type="township",
                                   reference_source="氣象署", now=start, max_age=timedelta(hours=1), max_distance_km=None)
        self.assertIsNotNone(selection)
        result = align_forecasts(segment, weather=sources["weather"], air=sources["air"], townships=towns, fetched_at=start,
                                 weather_max_age=timedelta(hours=2), air_max_age=timedelta(hours=2))
        self.assertEqual(result.quality["thermal"], "available")
        self.assertEqual(result.quality["air"], "spatially-coarse")
        for snapshot in result.snapshots:
            save_official_snapshot(snapshot)
        self.assertEqual(segment.snapshots.count(), 2)

        def fail():
            raise SourceError("不可用")

        failed = collect_sources({"weather": lambda: parse_cwa_forecast(cwa), "air": fail})
        result = align_forecasts(segment, weather=failed["weather"], air=failed["air"], townships=towns, fetched_at=start,
                                 weather_max_age=timedelta(hours=2), air_max_age=timedelta(hours=2))
        self.assertEqual(result.quality["thermal"], "available")
        self.assertEqual(result.quality["air"], "unavailable")

        fresh_segment = ItinerarySegment.objects.create(itinerary=itinerary, place_name="臺中市南區", county="臺中市", township="南區",
                                                        start_time=start, end_time=start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        refreshed = refresh_forecasts(fresh_segment, get_weather=lambda: parse_cwa_forecast(cwa), get_air=fail,
                                      townships=towns, clock=lambda: start, weather_max_age=timedelta(hours=2),
                                      air_max_age=timedelta(hours=2), weather_source="cwa:臺中市:short")
        self.assertEqual(refreshed.quality["thermal"], "available")
        self.assertEqual(fresh_segment.snapshots.count(), 1)
        self.assertEqual(fresh_segment.snapshots.get().source_type, "cwa:臺中市:short")
        observation_rows = [{"siteid": "1", "sitename": "測站", "latitude": 24.1, "longitude": 120.6,
                             "published_at": start, "aqi": 40, "pollutant": "PM2.5"}]
        observed = refresh_forecasts(fresh_segment, get_weather=lambda: parse_cwa_forecast(cwa), get_air=lambda: parse_forecast(air),
                                     get_observations=lambda: observation_rows, observation_max_age=timedelta(hours=1),
                                     townships=towns, clock=lambda: start, weather_max_age=timedelta(hours=2),
                                     air_max_age=timedelta(hours=2), weather_source="cwa:臺中市:short")
        self.assertEqual(observed.quality["air"], "spatially-coarse")
        self.assertEqual(len([item for item in observed.snapshots if item.data_kind == "observation"]), 1)
        self.assertFalse(any(item.source_type == "aqf_p_01" for item in observed.snapshots))
        future_segment = ItinerarySegment.objects.create(itinerary=itinerary, place_name="臺中市南區", county="臺中市", township="南區",
                                                         start_time=start + timedelta(minutes=30), end_time=start + timedelta(hours=1),
                                                         activity_type="walk", outdoor_exposure="outdoor")
        future = refresh_forecasts(future_segment, get_weather=lambda: parse_cwa_forecast(cwa), get_air=lambda: parse_forecast(air),
                                   get_observations=lambda: observation_rows, observation_max_age=timedelta(hours=1),
                                   townships=towns, clock=lambda: start, weather_max_age=timedelta(hours=2),
                                   air_max_age=timedelta(hours=2), weather_source="cwa:臺中市:short")
        self.assertTrue(any(item.source_type == "aqf_p_01" for item in future.snapshots))
        self.assertFalse(any(item.data_kind == "observation" for item in future.snapshots))
        fresh_segment.latitude, fresh_segment.longitude = 24.1, 120.6
        fresh_segment.save(update_fields=["latitude", "longitude"])
        fresh_segment.refresh_from_db()
        blocked = refresh_forecasts(fresh_segment, get_weather=lambda: parse_cwa_forecast(cwa), get_air=fail,
                                    townships=towns, clock=lambda: start, weather_max_age=timedelta(hours=2),
                                    air_max_age=timedelta(hours=2), weather_source="cwa:臺中市:short")
        self.assertEqual(blocked.snapshots, [])
        self.assertIn("使用者座標尚未完成行政區驗證", blocked.limitations)
        boundary = TownshipBoundary("臺中市", "南區", Polygon([(120.5, 24), (120.7, 24), (120.7, 24.2), (120.5, 24.2)]))
        located = refresh_forecasts(fresh_segment, get_weather=lambda: parse_cwa_forecast(cwa), get_air=lambda: parse_forecast(air),
                                    get_observations=lambda: observation_rows, observation_max_age=timedelta(hours=1),
                                    townships=towns, boundaries=(boundary,), position_accuracy_m=10, clock=lambda: start,
                                    weather_max_age=timedelta(hours=2), air_max_age=timedelta(hours=2), weather_source="cwa:臺中市:short")
        observation = next(item for item in located.snapshots if item.data_kind == "observation")
        observation.refresh_from_db()
        self.assertEqual(observation.reference_type, "user")
        self.assertEqual(observation.reference_source, "使用者提供座標")
        self.assertEqual(observation.station_id, "1")
        self.assertEqual(observation.segment.latitude, 24.1)

        fresh_segment.longitude = 120.8
        fresh_segment.save(update_fields=["longitude"])
        count_before = fresh_segment.snapshots.count()
        mismatch = refresh_forecasts(fresh_segment, get_weather=lambda: parse_cwa_forecast(cwa), get_air=fail,
                                     townships=towns, boundaries=(boundary,), position_accuracy_m=10, clock=lambda: start,
                                     weather_max_age=timedelta(hours=2), air_max_age=timedelta(hours=2), weather_source="cwa:臺中市:short")
        self.assertEqual(mismatch.snapshots, [])
        self.assertEqual(fresh_segment.snapshots.count(), count_before)
