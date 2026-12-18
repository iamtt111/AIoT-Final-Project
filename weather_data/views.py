from pathlib import Path
import os
import math

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from pyproj.exceptions import ProjError
from shapely.errors import GEOSException

from .forms import LocationChoiceForm
from .geography import GeographyError, load_boundaries, load_townships, townships_by_county, validate_position
from .official_sources import SourceError, fetch_configured_dataset, parse_aqi, parse_cwa_forecast
from .stations import distance_km, stations_from_aqi, township_reference


def station_preview(county, township, reference: tuple[float, float] | None = None):
    source = "目前位置" if reference is not None else "氣象署鄉鎮代表點"
    if reference is None:
        try:
            weather = parse_cwa_forecast(fetch_configured_dataset(f"cwa:{county}:short"))
            reference = township_reference(weather, county, township)
            if reference is None:
                return {"error": "氣象署未提供可確認的鄉鎮代表點，無法選擇測站"}
        except SourceError:
            return {"error": "無法取得氣象署鄉鎮代表點，請檢查憑證或稍後再試"}
    try:
        records = parse_aqi(fetch_configured_dataset("moenv_aqi"))
        stations = [s for s in stations_from_aqi(records) if s.station_id and s.name
                    and math.isfinite(s.latitude) and math.isfinite(s.longitude)
                    and -90 <= s.latitude <= 90 and -180 <= s.longitude <= 180]
        if not stations:
            return {"error": "環境部未提供可定位的測站資料"}
        station = min(stations, key=lambda s: (distance_km(*reference, s.latitude, s.longitude), s.station_id))
        return {"station": station, "distance": distance_km(*reference, station.latitude, station.longitude),
                "reference_source": source}
    except SourceError:
        return {"error": "無法取得環境部測站資料，請檢查憑證或稍後再試"}


def location_options(request):
    default_path = Path(settings.BASE_DIR) / "local_data" / "town-boundaries-1140318.zip"
    archive_path = Path(os.environ.get("TOWN_BOUNDARY_ARCHIVE", str(default_path)))
    try:
        townships = load_townships(archive_path)
    except GeographyError:
        return HttpResponse("行政區圖資不可用，請依 README 設定官方資料", status=503, content_type="text/plain; charset=utf-8")
    groups = townships_by_county(townships)
    form = LocationChoiceForm((request.POST if request.method == "POST" else request.GET) or None, townships=townships)
    result = None
    if form.is_bound and form.is_valid():
        if form.cleaned_data["latitude"] is not None:
            if request.method != "POST":
                result = {"error": "定位資料請使用頁面上的定位按鈕提交"}
            else:
                try:
                    data = form.cleaned_data
                    state = validate_position(load_boundaries(archive_path), county=data["county"], township=data["township"],
                                              latitude=data["latitude"], longitude=data["longitude"], accuracy=data["accuracy"])
                    result = station_preview(data["county"], data["township"], (data["latitude"], data["longitude"]))
                    if state == "mismatch":
                        result["warning"] = "目前位置與選擇的行政區不一致；以下僅為目前位置附近的測站資訊，不能作為所選行政區的已驗證資料"
                    elif state != "valid":
                        result["warning"] = "定位誤差範圍可能跨越行政區邊界，無法確認位置；以下僅為目前位置附近的測站資訊"
                except (GeographyError, ProjError, GEOSException):
                    result = station_preview(data["county"], data["township"], (data["latitude"], data["longitude"]))
                    result["warning"] = "無法驗證定位與行政區；以下僅為目前位置附近的測站資訊"
        else:
            result = station_preview(form.cleaned_data["county"], form.cleaned_data["township"])
    options = {county: [town.name for town in rows] for county, rows in groups.items()}
    return render(request, "weather_data/location_options.html", {"form": form, "options": options, "result": result})
