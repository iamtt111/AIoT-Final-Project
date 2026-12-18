"""依指定參考點選擇有效測站，保留代表性限制。"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Station:
    station_id: str
    name: str
    latitude: float
    longitude: float
    published_at: datetime
    aqi: float | None


@dataclass(frozen=True)
class StationSelection:
    station: Station
    distance_km: float
    reference_type: str
    reference_source: str
    limitations: tuple[str, ...]


def township_reference(records: list[dict], county: str, township: str) -> tuple[float, float] | None:
    """僅在相同縣市與鄉鎮且代表點一致時回傳氣象署參考點。"""
    points = {(row.get("latitude"), row.get("longitude")) for row in records
              if row.get("county") == county and row.get("township") == township}
    if len(points) != 1:
        return None
    latitude, longitude = next(iter(points))
    if not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
        return None
    if not math.isfinite(latitude) or not math.isfinite(longitude) or not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return float(latitude), float(longitude)


def stations_from_aqi(records: list[dict]) -> list[Station]:
    result = []
    for record in records:
        latitude, longitude = record.get("latitude"), record.get("longitude")
        published_at, aqi = record.get("published_at"), record.get("aqi")
        station_id, name = record.get("siteid"), record.get("sitename")
        if (isinstance(latitude, (int, float)) and isinstance(longitude, (int, float))
                and isinstance(published_at, datetime) and isinstance(station_id, str) and isinstance(name, str)
                and (aqi is None or isinstance(aqi, (int, float)))):
            result.append(Station(station_id, name, latitude, longitude, published_at, aqi))
    return result


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0088
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    angle = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * radius_km * math.asin(min(1.0, math.sqrt(angle)))


def select_station(stations: list[Station], *, latitude: float | None, longitude: float | None, reference_type: str, reference_source: str, now: datetime, max_age: timedelta | None, max_distance_km: float | None) -> StationSelection | None:
    if latitude is None or longitude is None or not math.isfinite(latitude) or not math.isfinite(longitude) or not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    if reference_type not in {"user", "township"} or not reference_source or now.utcoffset() is None:
        return None
    if max_age is None or max_age <= timedelta(0):
        return None
    valid = [s for s in stations if s.station_id and s.name and math.isfinite(s.latitude) and math.isfinite(s.longitude) and -90 <= s.latitude <= 90 and -180 <= s.longitude <= 180 and s.aqi is not None and math.isfinite(s.aqi) and s.aqi >= 0 and s.published_at.utcoffset() is not None and timedelta(0) <= now - s.published_at <= max_age]
    if not valid:
        return None
    station = min(valid, key=lambda s: (distance_km(latitude, longitude, s.latitude, s.longitude), s.station_id))
    distance = distance_km(latitude, longitude, station.latitude, station.longitude)
    limitations = ["測站觀測不能視為參考點的精確數值"]
    if reference_type == "township":
        limitations.append("距離相對於行政區代表點，不是使用者實際位置")
    if max_distance_km is None or not math.isfinite(max_distance_km) or max_distance_km <= 0:
        limitations.append("測站距離適用條件尚未確認")
    elif distance > max_distance_km:
        limitations.append("測站距離超出已設定的適用條件")
    return StationSelection(station, distance, reference_type, reference_source, tuple(limitations))
