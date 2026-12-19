"""將官方空品區預報按日期和區段保守對應行程。"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .models import EnvironmentalSnapshot, ItinerarySegment


PERIOD_HOURS = {"上午": (0, 12), "下午": (12, 24), "全日": (0, 24)}


def air_forecast_snapshots(segment: ItinerarySegment, records: list[dict], *, region: str | None, fetched_at: datetime, max_age: timedelta | None = None, include_unverified: bool = False, allow_partial: bool = False) -> list[EnvironmentalSnapshot]:
    if region is None or (max_age is None and not include_unverified) or (max_age is not None and max_age <= timedelta(0)) or fetched_at.utcoffset() is None or segment.start_time.utcoffset() is None or segment.end_time.utcoffset() is None:
        return []
    result = []
    for row in records:
        day, period, published, aqi = row.get("forecast_date"), row.get("timeperiod"), row.get("published_at"), row.get("aqi")
        if row.get("area") != region or not isinstance(day, date) or period not in PERIOD_HOURS:
            continue
        if not isinstance(published, datetime) or published.utcoffset() is None or published > fetched_at:
            continue
        stale = max_age is not None and fetched_at - published > max_age
        if stale and not include_unverified:
            continue
        if not isinstance(aqi, (int, float)) or isinstance(aqi, bool):
            continue
        start_hour, end_hour = PERIOD_HOURS[period]
        midnight = datetime.combine(day, time.min, tzinfo=ZoneInfo("Asia/Taipei"))
        start, end = midnight + timedelta(hours=start_hour), midnight + timedelta(hours=end_hour)
        full_coverage = start <= segment.start_time < segment.end_time <= end
        if not full_coverage and not (allow_partial and start < segment.end_time and segment.start_time < end):
            continue
        pollutant = row.get("majorpollutant")
        if not isinstance(pollutant, str):
            pollutant = None
        result.append(EnvironmentalSnapshot(segment=segment, source_name="環境部", source_type="aqf_p_01",
                      data_kind="forecast", published_at=published, fetched_at=fetched_at, valid_from=start,
                      valid_until=end, spatial_reference=region, reference_type="air_region", reference_source="環境部空品區預報",
                      major_pollutant=pollutant or None, limitations=["空品區預報無法代表個別地點的精確數值"] + (["僅涵蓋行程部分時段"] if not full_coverage else []) + (["資料超過新鮮度門檻，僅供查閱"] if stale else ["新鮮度條件尚未確認，僅供查閱"] if max_age is None else []),
                      values={"aqi": aqi}, quality={"rain": "missing", "uv": "missing", "air": "stale" if stale else "unavailable" if not full_coverage else "spatially-coarse" if max_age is not None else "unavailable", "thermal": "missing"}, synthetic=False))
    return result
