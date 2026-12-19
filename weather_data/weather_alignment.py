"""將具有明確有效區間的官方氣象因子保守對應行程。"""

from datetime import datetime, timedelta

from .models import EnvironmentalSnapshot, ItinerarySegment
from .official_sources import SourceError, optional_number


# 相同數值欄位只對應語義一致的官方因子，逐點數值不推算有效期間
ELEMENTS = {
    "平均溫度": ("Temperature", "temperature", "thermal"),
    "平均相對濕度": ("RelativeHumidity", "humidity", "thermal"),
    "3小時降雨機率": ("ProbabilityOfPrecipitation", "precipitation_probability", "rain"),
    "12小時降雨機率": ("ProbabilityOfPrecipitation", "precipitation_probability", "rain"),
    "紫外線指數": ("UVIndex", "uv_index", "uv"),
}


def weather_snapshots(segment: ItinerarySegment, records: list[dict], *, source_type: str, fetched_at: datetime, max_age: timedelta | None = None, include_unverified: bool = False, allow_partial: bool = False) -> list[EnvironmentalSnapshot]:
    if (max_age is None and not include_unverified) or (max_age is not None and max_age <= timedelta(0)):
        return []
    result = []
    for row in records:
        if row.get("county") != segment.county or row.get("township") != segment.township:
            continue
        element = row.get("element")
        spec = ELEMENTS.get(element) if isinstance(element, str) else None
        start, end, published = row.get("valid_from"), row.get("valid_until"), row.get("published_at")
        if not spec or not isinstance(start, datetime) or not isinstance(end, datetime) or not isinstance(published, datetime) or not all(value.utcoffset() is not None for value in (start, end, published, fetched_at)):
            continue
        if published > fetched_at:
            continue
        if start >= end:
            continue
        stale = max_age is not None and fetched_at - published > max_age
        if stale and not include_unverified:
            continue
        if segment.start_time.utcoffset() is None or segment.end_time.utcoffset() is None:
            continue
        full_coverage = start <= segment.start_time < segment.end_time <= end
        if not full_coverage and not (allow_partial and start < segment.end_time and segment.start_time < end):
            continue
        raw_values = row.get("time", {}).get("ElementValue", [])
        if not isinstance(raw_values, list) or len(raw_values) != 1 or not isinstance(raw_values[0], dict):
            continue
        field, value_name, aspect = spec
        try:
            number = optional_number(raw_values[0].get(field))
        except SourceError:
            continue
        if number is None or (value_name in {"precipitation_probability", "humidity"} and not 0 <= number <= 100) or (value_name == "uv_index" and number < 0):
            continue
        quality = {"rain": "missing", "uv": "missing", "air": "missing", "thermal": "missing"}
        quality[aspect] = "stale" if stale else "unavailable" if not full_coverage else "available" if max_age is not None else "unavailable"
        result.append(EnvironmentalSnapshot(segment=segment, source_name="中央氣象署", source_type=source_type,
                      data_kind="forecast", published_at=published, fetched_at=fetched_at, valid_from=start,
                      valid_until=end, spatial_reference=f"{segment.county}{segment.township}",
                      reference_type="township", reference_source="中央氣象署鄉鎮預報代表點",
                      limitations=["鄉鎮代表點預報可能無法代表行政區內所有地點"] + (["僅涵蓋行程部分時段"] if not full_coverage else []) + (["資料超過新鮮度門檻，僅供查閱"] if stale else ["新鮮度條件尚未確認，僅供查閱"] if max_age is None else []),
                      values={value_name: number}, quality=quality, synthetic=False))
    return result
