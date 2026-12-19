"""訪客查詢：只組合工作階段所需的官方預報，不保存行程或決策。"""

from datetime import datetime, timedelta
import math

from django.utils import timezone

from .air_alignment import air_forecast_snapshots
from .geography import air_region
from .models import ItinerarySegment
from .official_sources import SourceError, fetch_configured_dataset, fetch_configured_latest_forecast, parse_aqi, parse_cwa_forecast
from .stations import distance_km, stations_from_aqi, township_reference
from .weather_alignment import weather_snapshots


def guest_forecasts(confirmed, townships):
    results = []
    for stop in confirmed:
        segment = ItinerarySegment(county=stop["county"], township=stop["township"],
                                   start_time=datetime.fromisoformat(stop["start_time"]),
                                   end_time=datetime.fromisoformat(stop["end_time"]))
        snapshots = []
        warnings = []
        weather_records = []
        for suffix in ("short", "week"):
            source = f"cwa:{segment.county}:{suffix}"
            try:
                records = parse_cwa_forecast(fetch_configured_dataset(source))
                if suffix == "short":
                    weather_records = records
                snapshots.extend(weather_snapshots(segment, records, source_type=source, fetched_at=timezone.now(),
                                                    max_age=timedelta(hours=8), include_unverified=True, allow_partial=True))
            except SourceError:
                warnings.append("部分氣象預報來源暫時不可用")
        region = air_region(segment.county, segment.township, townships)
        if region:
            try:
                records = fetch_configured_latest_forecast()
                snapshots.extend(air_forecast_snapshots(segment, records, region=region, fetched_at=timezone.now(),
                                                         max_age=timedelta(hours=14), include_unverified=True, allow_partial=True))
            except SourceError:
                warnings.append("空品預報來源暫時不可用")
        else:
            warnings.append("此行政區的空品預報範圍尚未確認")
        selected: dict[tuple[str, datetime, datetime], tuple[tuple[datetime, float], dict]] = {}
        for snapshot in snapshots:
            for key, value in snapshot.values.items():
                interval_key = (key, snapshot.valid_from, snapshot.valid_until)
                existing = selected.get(interval_key)
                rank = (snapshot.published_at, -(snapshot.valid_until - snapshot.valid_from).total_seconds())
                if existing is None or rank > existing[0]:
                    selected[interval_key] = (rank, {"key": key, "value": value, "data_kind": "forecast", "source": snapshot.source_name,
                        "location": snapshot.spatial_reference, "published_at": snapshot.published_at.isoformat(),
                        "valid_from": snapshot.valid_from.isoformat(), "valid_until": snapshot.valid_until.isoformat(),
                        "display_published": timezone.localtime(snapshot.published_at).strftime("%Y/%m/%d %H:%M"),
                        "display_valid_from": timezone.localtime(snapshot.valid_from).strftime("%m/%d %H:%M"),
                        "display_valid_until": timezone.localtime(snapshot.valid_until).strftime("%m/%d %H:%M"),
                        "limitations": snapshot.limitations})
        observation = None
        if not any(key == "aqi" for key, _, _ in selected):
            reference = township_reference(weather_records, segment.county, segment.township)
            if reference:
                try:
                    records = parse_aqi(fetch_configured_dataset("moenv_aqi"))
                    now = timezone.now()
                    stations = [station for station in stations_from_aqi(records) if station.station_id and station.name
                                and math.isfinite(station.latitude) and math.isfinite(station.longitude)
                                and -90 <= station.latitude <= 90 and -180 <= station.longitude <= 180
                                and station.published_at.utcoffset() is not None and station.published_at <= now
                                and (station.aqi is None or (math.isfinite(station.aqi) and station.aqi >= 0))]
                    if stations:
                        nearest = min(stations, key=lambda station: (distance_km(*reference, station.latitude, station.longitude), station.station_id, -station.published_at.timestamp()))
                        matches = [station for station in stations if station.station_id == nearest.station_id]
                        if len([station for station in matches if station.published_at == nearest.published_at]) == 1 and all((station.latitude, station.longitude) == (nearest.latitude, nearest.longitude) for station in matches):
                            observation = {"key": "aqi", "value": nearest.aqi, "source": "環境部",
                                           "location": nearest.name, "published_at": nearest.published_at.isoformat(),
                                           "display_published": timezone.localtime(nearest.published_at).strftime("%Y/%m/%d %H:%M"),
                                           "fetched_at": now.isoformat(), "distance_km": round(distance_km(*reference, nearest.latitude, nearest.longitude), 2),
                                           "data_kind": "observation", "limitations": ["目前測站觀測不是行程時段預報", "距離為行政區代表點至測站，代表性尚未確認"] + (["觀測超過專案測試新鮮度上限，僅供查閱"] if now - nearest.published_at > timedelta(hours=2) else [])}
                except SourceError:
                    warnings.append("最近測站觀測暫時不可用")
        results.append({"stop": stop, "values": [item[1] for item in selected.values()], "observation": observation, "warnings": list(dict.fromkeys(warnings))})
    return results
