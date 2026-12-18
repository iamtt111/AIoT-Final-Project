"""以已確認參考點及新鮮度條件建立當前測站觀測快照。"""

from datetime import datetime, timedelta

from .models import EnvironmentalSnapshot, ItinerarySegment
from .stations import select_station, stations_from_aqi


def observation_snapshot(segment: ItinerarySegment, records: list[dict], *, latitude: float | None, longitude: float | None,
                         reference_type: str, reference_source: str, now: datetime, max_age: timedelta | None,
                         max_distance_km: float | None, fetched_at: datetime | None = None) -> EnvironmentalSnapshot | None:
    if now.utcoffset() is None or segment.start_time.utcoffset() is None or segment.end_time.utcoffset() is None:
        return None
    if not (segment.start_time <= now < segment.end_time):
        return None
    selected = select_station(stations_from_aqi(records), latitude=latitude, longitude=longitude,
                              reference_type=reference_type, reference_source=reference_source, now=now,
                              max_age=max_age, max_distance_km=max_distance_km)
    if selected is None or max_age is None:
        return None
    station = selected.station
    matches = [row for row in records if row.get("siteid") == station.station_id and row.get("published_at") == station.published_at]
    if len(matches) != 1:
        return None
    pollutant = matches[0].get("pollutant")
    if not isinstance(pollutant, str):
        pollutant = None
    return EnvironmentalSnapshot(segment=segment, source_name="環境部", source_type="aqx_p_432", data_kind="observation",
                                 published_at=station.published_at, fetched_at=fetched_at or now, valid_from=station.published_at,
                                 valid_until=station.published_at + max_age, spatial_reference=station.name,
                                 reference_type=selected.reference_type, reference_source=selected.reference_source,
                                 station_id=station.station_id, station_name=station.name, station_distance_km=selected.distance_km,
                                 major_pollutant=pollutant or None, values={"aqi": station.aqi},
                                 quality={"rain": "missing", "uv": "missing", "air": "spatially-coarse", "thermal": "missing"},
                                 limitations=[*selected.limitations, "有效時段為設定的新鮮度上限，觀測值不代表未來預報"], synthetic=False)
