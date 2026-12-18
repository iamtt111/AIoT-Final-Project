from datetime import date, datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.test import TestCase

from .air_alignment import air_forecast_snapshots
from .decision_inputs import InputPolicy
from .decisions import decide_segment, replay
from .models import Itinerary, ItinerarySegment, PreferenceVersion
from .observation_alignment import observation_snapshot
from .recommendations import present
from .weather_alignment import weather_snapshots


class Phase2RuleIntegrationTests(TestCase):
    def test_current_observation_keeps_station_and_source_times(self):
        user = get_user_model().objects.create_user(username="observation-rules")
        trip = Itinerary.objects.create(user=user, name="行程")
        at = datetime(2026, 12, 19, 1, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=trip, place_name="南區", county="臺中市", township="南區", start_time=at - timedelta(minutes=20), end_time=at + timedelta(minutes=20), activity_type="walk", outdoor_exposure="outdoor")
        pref = PreferenceVersion.objects.create(user=user, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")
        rows = [{"siteid": "1", "sitename": "測站", "latitude": 24.1, "longitude": 120.6, "published_at": at - timedelta(minutes=30), "aqi": 120, "pollutant": "PM2.5"}]
        snapshot = observation_snapshot(segment, rows, latitude=24.1, longitude=120.6, reference_type="user", reference_source="使用者提供座標", now=at, max_age=timedelta(hours=1), max_distance_km=5)
        assert snapshot is not None
        snapshot.synthetic = True
        snapshot.full_clean()
        snapshot.save()
        decisions = decide_segment(segment, pref, [snapshot], at=at, policy=InputPolicy(timedelta(hours=1), True, max_station_distance_km=5))
        air = next(d for d in decisions if d.rule_id == "aqi-category")
        self.assertEqual(air.evidence["result"]["status"], "available")
        self.assertEqual(air.evidence["snapshot"]["data_kind"], "observation")
        self.assertEqual(air.evidence["snapshot"]["station_id"], "1")
        self.assertEqual(air.evidence["snapshot"]["fetched_at"], at.isoformat())

    def test_multi_stop_preserves_pollutants_and_independent_missing_aspects(self):
        user = get_user_model().objects.create_user(username="multi-rule-integration")
        trip = Itinerary.objects.create(user=user, name="多站")
        at = datetime(2026, 12, 19, 1, tzinfo=timezone.utc)
        pref = PreferenceVersion.objects.create(user=user, version=1, rain_tolerance="normal", sun_protection_priority="none", air_quality_sensitivity="normal", thermal_preference="normal")
        pref.air_quality_sensitivity = "sensitive"
        pref.save()
        all_decisions = []
        for township, pollutant in (("南區", "PM2.5"), ("北區", "O3")):
            segment = ItinerarySegment.objects.create(itinerary=trip, place_name=township, county="臺中市", township=township, start_time=at, end_time=at + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
            air = [{"area": "中部", "forecast_date": date(2026, 12, 19), "timeperiod": "上午", "published_at": at - timedelta(hours=1), "aqi": 120, "majorpollutant": pollutant}]
            sources = air_forecast_snapshots(segment, air, region="中部", fetched_at=at, max_age=timedelta(hours=2))
            for source in sources:
                source.synthetic = True
                source.full_clean()
                source.save()
            all_decisions.extend(decide_segment(segment, pref, sources, at=at, policy=InputPolicy(timedelta(hours=2), True, "中部")))
        output = present(all_decisions)
        self.assertEqual(len(output["reminders"]), 1)
        self.assertEqual(output["reminders"][0]["priority"], "protection")
        self.assertEqual({item["result"]["pollutant"] for item in output["reminders"][0]["items"]}, {"PM2.5", "O3"})
        self.assertTrue(all(item["preference_note"] for item in output["reminders"][0]["items"]))
        self.assertEqual(len(output["unavailable"]), 6)
        for decision in all_decisions:
            decision.refresh_from_db()
            self.assertEqual(replay(decision), decision.evidence["result"])

    def test_aligned_sources_produce_replayable_independent_decisions(self):
        user = get_user_model().objects.create_user(username="integration-rules")
        trip = Itinerary.objects.create(user=user, name="行程")
        at = datetime(2026, 12, 19, 1, tzinfo=timezone.utc)
        segment = ItinerarySegment.objects.create(itinerary=trip, place_name="南區", county="臺中市", township="南區", start_time=at, end_time=at + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        pref = PreferenceVersion.objects.create(user=user, version=1, rain_tolerance="normal", sun_protection_priority="none", air_quality_sensitivity="normal", thermal_preference="normal")
        weather = [{"county": "臺中市", "township": "南區", "element": "紫外線指數", "published_at": at - timedelta(hours=1), "valid_from": at, "valid_until": at + timedelta(hours=2), "time": {"ElementValue": [{"UVIndex": "5"}]}}]
        air = [{"area": "中部", "forecast_date": date(2026, 12, 19), "timeperiod": "上午", "published_at": at - timedelta(hours=1), "aqi": 120, "majorpollutant": "PM2.5"}]
        sources = weather_snapshots(segment, weather, source_type="cwa:臺中市:week", fetched_at=at, max_age=timedelta(hours=2)) + air_forecast_snapshots(segment, air, region="中部", fetched_at=at, max_age=timedelta(hours=2))
        for source in sources:
            source.synthetic = True
            source.full_clean()
            source.save()
        decisions = decide_segment(segment, pref, sources, at=at, policy=InputPolicy(timedelta(hours=2), True, "中部"))
        output = present(decisions)
        self.assertEqual(len(output["reminders"]), 2)
        self.assertEqual(len(output["unavailable"]), 2)
        for decision in decisions:
            decision.refresh_from_db()
            self.assertEqual(replay(decision), decision.evidence["result"])
        air_decision = next(d for d in decisions if d.rule_id == "aqi-category")
        self.assertEqual(air_decision.evidence["snapshot"]["data_kind"], "forecast")
        self.assertEqual(air_decision.evidence["snapshot"]["major_pollutant"], "PM2.5")
        self.assertTrue(air_decision.evidence["snapshot"]["synthetic"])
        self.assertIn("使用合成測試資料，非真實官方資料", air_decision.limitations)
        self.assertEqual(air_decision.evidence["snapshot"]["published_at"], (at - timedelta(hours=1)).isoformat())
