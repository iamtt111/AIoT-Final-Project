"""整合彼此獨立的官方預報結果，保留每個面向的可用狀態。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from collections.abc import Callable
import math

from django.db import transaction
from django.utils import timezone

from .air_alignment import air_forecast_snapshots
from .geography import GeographyError, Township, TownshipBoundary, air_region, validate_position
from pyproj.exceptions import ProjError
from shapely.errors import GEOSException
from .models import EnvironmentalSnapshot, ItinerarySegment, RawStationObservation
from .observation_alignment import observation_snapshot
from .official_sources import DATASETS
from .source_service import SourceResult
from .source_service import collect_sources
from .snapshots import save_official_snapshot
from .stations import township_reference, stations_from_aqi, distance_km
from .weather_alignment import weather_snapshots


@dataclass(frozen=True)
class ForecastResult:
    snapshots: list[EnvironmentalSnapshot]
    quality: dict[str, str]
    limitations: tuple[str, ...]


def align_forecasts(segment: ItinerarySegment, *, weather: SourceResult, air: SourceResult,
                    townships: tuple[Township, ...], fetched_at: datetime,
                    weather_max_age: timedelta | None, air_max_age: timedelta | None,
                    weather_fetched_at: datetime | None = None, air_fetched_at: datetime | None = None,
                    include_unverified: bool = False) -> ForecastResult:
    snapshots: list[EnvironmentalSnapshot] = []
    limitations = []
    valid_location = any(t.county == segment.county and t.name == segment.township for t in townships)
    if not valid_location:
        limitations.append("行政區未能確認")
    if weather.available and isinstance(weather.records, list) and valid_location:
        snapshots.extend(weather_snapshots(segment, weather.records, source_type=weather.source, fetched_at=weather_fetched_at or fetched_at, max_age=weather_max_age, include_unverified=include_unverified))
    else:
        limitations.append("氣象來源或地點不可用")
    region = air_region(segment.county or "", segment.township or "", townships)
    if air.available and isinstance(air.records, list) and region:
        snapshots.extend(air_forecast_snapshots(segment, air.records, region=region, fetched_at=air_fetched_at or fetched_at, max_age=air_max_age, include_unverified=include_unverified))
    else:
        limitations.append("空品來源或空品區不可用")
    quality = {aspect: "unavailable" for aspect in ("rain", "uv", "air", "thermal")}
    for snapshot in snapshots:
        for aspect, status in snapshot.quality.items():
            if status in {"available", "spatially-coarse"}:
                quality[aspect] = status
    if weather_max_age is None or air_max_age is None:
        limitations.append("部分來源的新鮮度條件尚未設定")
    return ForecastResult(snapshots, quality, tuple(limitations))


def refresh_forecasts(segment: ItinerarySegment, *, get_weather: Callable[[], object], get_air: Callable[[], object],
                      townships: tuple[Township, ...],
                      weather_max_age: timedelta | None, air_max_age: timedelta | None,
                      weather_source: str, get_observations: Callable[[], object] | None = None,
                      observation_max_age: timedelta | None = None, max_station_distance_km: float | None = None,
                      boundaries: tuple[TownshipBoundary, ...] | None = None, position_accuracy_m: float | None = None,
                      clock: Callable[[], datetime] = timezone.now, include_unverified: bool = False,
                      get_weather_week: Callable[[], object] | None = None) -> ForecastResult:
    """驗證位置後取得並保存行程的官方來源快照。"""
    if segment.latitude is not None or segment.longitude is not None:
        if segment.latitude is None or segment.longitude is None or boundaries is None or position_accuracy_m is None:
            return ForecastResult([], {aspect: "unavailable" for aspect in ("rain", "uv", "air", "thermal")}, ("使用者座標尚未完成行政區驗證",))
        try:
            state = validate_position(boundaries, county=segment.county or "", township=segment.township or "",
                                      latitude=segment.latitude, longitude=segment.longitude, accuracy=position_accuracy_m)
        except (GeographyError, ProjError, GEOSException):
            state = "unknown"
        if state != "valid":
            return ForecastResult([], {aspect: "unavailable" for aspect in ("rain", "uv", "air", "thermal")}, ("使用者座標與行政區不一致或無法確認",))
    if weather_source not in DATASETS or weather_source not in {f"cwa:{segment.county}:short", f"cwa:{segment.county}:week"}:
        return ForecastResult([], {aspect: "unavailable" for aspect in ("rain", "uv", "air", "thermal")}, ("氣象資料集與行政區不一致",))
    if (not isinstance(segment.start_time, datetime) or not isinstance(segment.end_time, datetime)
            or segment.start_time.utcoffset() is None or segment.end_time.utcoffset() is None
            or segment.start_time >= segment.end_time):
        return ForecastResult([], {aspect: "unavailable" for aspect in ("rain", "uv", "air", "thermal")}, ("行程時段無效",))
    fetched_times: dict[str, datetime] = {}
    def capture(name: str, fetch: Callable[[], object]) -> object:
        value = fetch()
        fetched_times[name] = clock()
        return value
    fetchers = {weather_source: lambda: capture(weather_source, get_weather),
                "aqf_p_01": lambda: capture("aqf_p_01", get_air)}
    if get_observations is not None:
        fetchers["aqx_p_432"] = lambda: capture("aqx_p_432", get_observations)
    week_source = f"cwa:{segment.county}:week"
    if get_weather_week is not None and week_source != weather_source:
        fetchers[week_source] = lambda: capture(week_source, get_weather_week)
    sources = collect_sources(fetchers)
    now = clock()
    current = segment.start_time <= now < segment.end_time
    future = now < segment.start_time
    air = sources["aqf_p_01"] if future else SourceResult("aqf_p_01", False, None, "目前行程不使用空品預報")
    result = align_forecasts(segment, weather=sources[weather_source], air=air, townships=townships,
                             fetched_at=now, weather_fetched_at=fetched_times.get(weather_source), air_fetched_at=fetched_times.get("aqf_p_01"),
                             weather_max_age=weather_max_age, air_max_age=air_max_age, include_unverified=include_unverified)
    week_records = sources[week_source].records if week_source in sources and sources[week_source].available else None
    if isinstance(week_records, list):
        if any(t.county == segment.county and t.name == segment.township for t in townships):
            week_snapshots = weather_snapshots(segment, week_records, source_type=week_source,
                                               fetched_at=fetched_times.get(week_source) or now,
                                               max_age=weather_max_age, include_unverified=include_unverified)
            result.snapshots.extend(week_snapshots)
            for snapshot in week_snapshots:
                for aspect, status in snapshot.quality.items():
                    if status in {"available", "spatially-coarse"}:
                        result.quality[aspect] = status
    valid_location = any(t.county == segment.county and t.name == segment.township for t in townships)
    raw_observation = None
    if (current or include_unverified) and get_observations is not None and valid_location:
        weather_records = sources[weather_source].records
        observation_records = sources["aqx_p_432"].records
        ref = ((segment.latitude, segment.longitude) if segment.latitude is not None and segment.longitude is not None else
               township_reference(weather_records, segment.county or "", segment.township or "") if isinstance(weather_records, list) else None)
        if ref is not None and isinstance(observation_records, list):
            if include_unverified:
                candidates = [s for s in stations_from_aqi(observation_records) if s.station_id and s.name and math.isfinite(s.latitude) and math.isfinite(s.longitude) and -90 <= s.latitude <= 90 and -180 <= s.longitude <= 180 and s.published_at.utcoffset() is not None and s.published_at <= now and (s.aqi is None or (math.isfinite(s.aqi) and s.aqi >= 0))]
                if candidates:
                    station = min(candidates, key=lambda s: (distance_km(ref[0], ref[1], s.latitude, s.longitude), s.station_id, -s.published_at.timestamp()))
                    matches = [s for s in candidates if s.station_id == station.station_id]
                    newest = [s for s in matches if s.published_at == station.published_at]
                    if len(newest) == 1 and all((s.latitude, s.longitude) == (station.latitude, station.longitude) for s in matches):
                        raw_observation = RawStationObservation(segment=segment, station_id=station.station_id, station_name=station.name, aqi=station.aqi, published_at=station.published_at, fetched_at=fetched_times.get("aqx_p_432") or now, distance_km=distance_km(ref[0], ref[1], station.latitude, station.longitude), reference_type="user" if segment.latitude is not None else "township", reference_source="使用者提供座標" if segment.latitude is not None else "中央氣象署鄉鎮代表點")
            observation = observation_snapshot(segment, observation_records, latitude=ref[0], longitude=ref[1],
                                               reference_type="user" if segment.latitude is not None else "township",
                                               reference_source="使用者提供座標" if segment.latitude is not None else "中央氣象署鄉鎮代表點",
                                               now=now, max_age=observation_max_age, max_distance_km=max_station_distance_km,
                                               fetched_at=fetched_times.get("aqx_p_432"))
            if observation is not None:
                result.snapshots.append(observation)
                result.quality["air"] = "spatially-coarse"
                result = ForecastResult(result.snapshots, result.quality,
                                        tuple(item for item in result.limitations if item != "空品來源或空品區不可用"))
    with transaction.atomic():
        if raw_observation is not None:
            raw_observation.save()
        for snapshot in result.snapshots:
            save_official_snapshot(snapshot)
    return result
