from datetime import datetime, timedelta, timezone
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from .decision_inputs import InputPolicy, choose_snapshot, validate_ownership
from .models import EnvironmentalSnapshot, Itinerary, ItinerarySegment, PreferenceVersion
from .rule_engine import get_rule


class DecisionInputTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="input-owner")
        self.other = get_user_model().objects.create_user(username="input-other")
        trip = Itinerary.objects.create(user=self.user, name="行程")
        self.at = datetime(2026, 12, 18, tzinfo=timezone.utc)
        self.segment = ItinerarySegment.objects.create(itinerary=trip, place_name="測試", county="臺中市", township="南區", start_time=self.at, end_time=self.at + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        self.preference = PreferenceVersion.objects.create(user=self.user, version=1, rain_tolerance="normal", sun_protection_priority="normal", air_quality_sensitivity="normal", thermal_preference="normal")

    def snapshot(self, **changes):
        data = dict(segment=self.segment, source_name="中央氣象署", source_type="cwa:臺中市:week", data_kind="forecast", published_at=self.at,
                    fetched_at=self.at, valid_from=self.at, valid_until=self.at + timedelta(hours=2), spatial_reference="臺中市南區",
                    values={"uv_index": 3}, quality={"rain": "missing", "uv": "available", "air": "missing", "thermal": "missing"})
        return EnvironmentalSnapshot.objects.create(**(data | changes))

    def test_validate_owner_and_station(self):
        snapshot = self.snapshot()
        validate_ownership(self.segment, self.preference, [snapshot])
        self.preference.user = self.other
        with self.assertRaises(ValidationError):
            validate_ownership(self.segment, self.preference, [snapshot])
        other_segment = ItinerarySegment.objects.create(itinerary=self.segment.itinerary, place_name="另一站", start_time=self.at, end_time=self.at + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        self.preference.user = self.user
        with self.assertRaises(ValidationError):
            validate_ownership(other_segment, self.preference, [snapshot])

    def test_source_specific_freshness_boundaries(self):
        policy = InputPolicy(None, True, "中部", 5, {"cwa:臺中市:week": timedelta(hours=8), "aqf_p_01": timedelta(hours=14), "aqx_p_432": timedelta(hours=2)})
        cases: list[tuple[dict[str, Any], str, int]] = [
            ({}, "uv-protection", 8),
            ({"source_name": "環境部", "source_type": "aqf_p_01", "spatial_reference": "中部", "values": {"aqi": 55}, "quality": {"rain": "missing", "uv": "missing", "air": "spatially-coarse", "thermal": "missing"}}, "aqi-category", 14),
            ({"source_name": "環境部", "source_type": "aqx_p_432", "data_kind": "observation", "spatial_reference": "測站", "station_id": "1", "station_name": "測站", "station_distance_km": 2, "values": {"aqi": 55}, "quality": {"rain": "missing", "uv": "missing", "air": "spatially-coarse", "thermal": "missing"}}, "aqi-category", 2),
        ]
        for changes, rule_id, hours in cases:
            with self.subTest(source=changes.get("source_type", "cwa")):
                row = self.snapshot(**changes)
                rule = get_rule(rule_id, "1")
                self.assertEqual(choose_snapshot(self.segment, [row], rule, at=self.at + timedelta(hours=hours), policy=policy)[0], row)
                self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at + timedelta(hours=hours, seconds=1), policy=policy)[0])

    def test_quality_freshness_coverage_and_ambiguity(self):
        rule = get_rule("uv-protection", "1")
        good = self.snapshot()
        policy = InputPolicy(timedelta(hours=1))
        def choose(rows, at=self.at, selected_policy=policy):
            return choose_snapshot(self.segment, rows, rule, at=at, policy=selected_policy)
        self.assertEqual(choose([good])[0], good)
        self.assertIsNone(choose([good], selected_policy=InputPolicy(None))[0])
        self.assertIsNone(choose([good], at=self.at + timedelta(hours=2))[0])
        partial = self.snapshot(valid_until=self.at + timedelta(minutes=30))
        self.assertIsNone(choose([partial])[0])
        same_time = self.snapshot(values={"uv_index": 5})
        self.assertIsNone(choose([good, same_time])[0])
        self.assertIsNone(choose([same_time, good])[0])
        other_source = self.snapshot(source_type="cwa:臺中市:short", values={"uv_index": 4})
        self.assertIsNone(choose([good, other_source])[0])
        coarse = self.snapshot(quality={"rain": "missing", "uv": "spatially-coarse", "air": "missing", "thermal": "missing"})
        self.assertIsNone(choose([coarse])[0])
        self.assertEqual(choose([coarse], selected_policy=InputPolicy(timedelta(hours=1), True))[0], coarse)
        wrong_place = self.snapshot(spatial_reference="臺中市北區")
        self.assertIsNone(choose([wrong_place])[0])

    def test_air_forecast_requires_confirmed_region_and_source(self):
        row = self.snapshot(source_name="環境部", source_type="aqf_p_01", data_kind="forecast", spatial_reference="中部",
                            values={"aqi": 55}, quality={"rain": "missing", "uv": "missing", "air": "spatially-coarse", "thermal": "missing"})
        rule = get_rule("aqi-category", "1")
        self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), True))[0])
        self.assertEqual(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), True, "中部"))[0], row)
        self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), True, "北部"))[0])

    def test_future_observation_and_wrong_source_are_unavailable(self):
        self.segment.start_time = self.at + timedelta(hours=1)
        self.segment.end_time = self.at + timedelta(hours=2)
        self.segment.save()
        row = self.snapshot(source_name="環境部", source_type="aqx_p_432", data_kind="observation",
                            station_id="1", station_name="測站", station_distance_km=1, spatial_reference="測站", valid_until=self.at + timedelta(hours=3), values={"aqi": 42},
                            quality={"rain": "missing", "uv": "missing", "air": "available", "thermal": "missing"})
        rule = get_rule("aqi-category", "1")
        self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), max_station_distance_km=5))[0])
        row.data_kind = "forecast"
        self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), max_station_distance_km=5))[0])

    def test_observation_distance_requires_explicit_limit(self):
        row = self.snapshot(source_name="環境部", source_type="aqx_p_432", data_kind="observation", station_id="1", station_name="測站", station_distance_km=2, spatial_reference="測站", values={"aqi": 42}, quality={"rain": "missing", "uv": "missing", "air": "spatially-coarse", "thermal": "missing"})
        rule = get_rule("aqi-category", "1")
        self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), True))[0])
        self.assertIsNone(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), True, max_station_distance_km=1))[0])
        self.assertEqual(choose_snapshot(self.segment, [row], rule, at=self.at, policy=InputPolicy(timedelta(hours=1), True, max_station_distance_km=3))[0], row)
