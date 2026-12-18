"""由國土測繪中心版本化圖資讀取行政區選項。"""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile
import math

import shapefile
from pyproj import CRS, Transformer
from pyproj.transformer import TransformerGroup
from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform


BOUNDARY_DATASET = "https://data.gov.tw/dataset/7441"
BOUNDARY_VERSION = "1140318"
DBF_NAME = "TOWN_MOI_1140318.dbf"
AIR_REGION_SOURCE = "https://service.moenv.gov.tw/File/Get/moenv/zh-tw/EX2J97k4stnHSwQ"
AIR_REGION_COUNTIES = {
    "北部": ("新北市", "臺北市", "基隆市", "桃園市"),
    "竹苗": ("新竹縣", "新竹市", "苗栗縣"),
    "中部": ("臺中市", "彰化縣", "南投縣"),
    "雲嘉南": ("雲林縣", "嘉義縣", "嘉義市", "臺南市"),
    "高屏": ("高雄市", "屏東縣"),
    "宜蘭": ("宜蘭縣",),
    "花東": ("花蓮縣", "臺東縣"),
}


class GeographyError(Exception):
    """行政區資料不存在或內容不符合預期。"""


@dataclass(frozen=True)
class Township:
    county: str
    name: str
    code: str


@dataclass(frozen=True)
class TownshipBoundary:
    county: str
    name: str
    geometry: BaseGeometry


def load_boundaries(archive_path: Path) -> tuple[TownshipBoundary, ...]:
    """讀取主圖層和附帶圖層；僅提供 TWD97 圖形，不推定輸入座標系。"""
    result = []
    try:
        with ZipFile(archive_path) as archive:
            for prefix in ("TOWN_MOI_1140318", "Town_Majia_Sanhe"):
                files = {}
                for ext in ("shp", "shx", "dbf"):
                    entry = archive.getinfo(f"{prefix}.{ext}")
                    if entry.file_size > 25_000_000:
                        raise GeographyError("行政區圖層大小不符合預期")
                    files[ext] = BytesIO(archive.read(entry))
                reader = shapefile.Reader(shp=files["shp"], shx=files["shx"], dbf=files["dbf"], encoding="utf-8")
                for record in reader.iterShapeRecords():
                    attributes = record.record.as_dict()
                    geometry = shape(record.shape.__geo_interface__)
                    if geometry.is_empty or not geometry.is_valid:
                        raise GeographyError("行政區界線圖形無效")
                    result.append(TownshipBoundary(str(attributes["COUNTYNAME"]).strip(), str(attributes["TOWNNAME"]).strip(), geometry))
        if not result:
            raise GeographyError("行政區圖層為空")
        return tuple(result)
    except (OSError, BadZipFile, KeyError, shapefile.ShapefileException, UnicodeError, ValueError):
        raise GeographyError("無法讀取官方行政區界線圖層") from None


def locate_twd97(boundaries: tuple[TownshipBoundary, ...], *, latitude: float, longitude: float) -> set[tuple[str, str]]:
    if not math.isfinite(latitude) or not math.isfinite(longitude) or not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return set()
    point = Point(longitude, latitude)
    return {(boundary.county, boundary.name) for boundary in boundaries if boundary.geometry.covers(point)}


def wgs84_to_twd97(*, latitude: float, longitude: float) -> tuple[float, float, float]:
    """轉換明確標示為 WGS84 的座標，回傳 TWD97 緯度、經度與轉換精度（公尺）。"""
    area = CRS.from_epsg(3824).area_of_use
    if (not math.isfinite(latitude) or not math.isfinite(longitude) or area is None
            or not (area.south <= latitude <= area.north and area.west <= longitude <= area.east)):
        raise GeographyError("座標不在支援的臺灣地區範圍")
    group = TransformerGroup("EPSG:4326", "EPSG:3824", always_xy=True, allow_ballpark=False)
    if not group.best_available or not group.transformers or group.transformers[0].accuracy < 0:
        raise GeographyError("座標轉換或其精度不可用")
    transformer = group.transformers[0]
    bounds = transformer.area_of_use
    if bounds is None or not (bounds.south <= latitude <= bounds.north and bounds.west <= longitude <= bounds.east):
        raise GeographyError("座標位於轉換作業適用範圍之外")
    x, y = transformer.transform(longitude, latitude, errcheck=True)
    return float(y), float(x), float(transformer.accuracy)


def validate_position(boundaries: tuple[TownshipBoundary, ...], *, county: str, township: str,
                      latitude: float, longitude: float, accuracy: float) -> str:
    """考量瀏覽器定位精度及座標轉換精度，拒絕無法確認的邊界位置。"""
    if not math.isfinite(accuracy) or accuracy <= 0:
        return "unknown"
    lat, lon, conversion_accuracy = wgs84_to_twd97(latitude=latitude, longitude=longitude)
    point = Point(lon, lat)
    matches = locate_twd97(boundaries, latitude=lat, longitude=lon)
    targets = [b.geometry for b in boundaries if (b.county, b.name) == (county, township)]
    if not targets:
        return "unknown"
    projector = Transformer.from_crs("EPSG:3824", "EPSG:3826" if lon >= 120 else "EPSG:3825", always_xy=True)
    projected_point = transform(projector.transform, point)
    radius = accuracy + conversion_accuracy
    distances = [transform(projector.transform, geometry).boundary.distance(projected_point) for geometry in targets]
    if min(distances) <= radius or len(matches) > 1:
        return "unknown"
    return "valid" if matches == {(county, township)} else "mismatch"


def load_townships(archive_path: Path) -> tuple[Township, ...]:
    try:
        with ZipFile(archive_path) as archive:
            entry = archive.getinfo(DBF_NAME)
            if entry.file_size > 2_000_000:
                raise GeographyError("行政區資料大小不符合預期")
            dbf = archive.read(entry)
        reader = shapefile.Reader(dbf=BytesIO(dbf), encoding="utf-8")
        fields = {field[0] for field in reader.fields[1:]}
        if not {"COUNTYNAME", "TOWNNAME", "TOWNCODE"}.issubset(fields):
            raise GeographyError("行政區資料缺少必要欄位")
        result = []
        for record in reader.iterRecords():
            values = record.as_dict()
            county, name, code = (str(values[k]).strip() for k in ("COUNTYNAME", "TOWNNAME", "TOWNCODE"))
            if not county or not name or not code:
                raise GeographyError("行政區資料含有空白識別欄位")
            result.append(Township(county, name, code))
        if not result or len({(r.county, r.name) for r in result}) != len(result):
            raise GeographyError("行政區資料為空或含有重複選項")
        return tuple(sorted(result, key=lambda r: (r.county, r.name)))
    except (OSError, BadZipFile, KeyError, shapefile.ShapefileException, UnicodeError):
        raise GeographyError("無法讀取官方行政區圖資") from None


def townships_by_county(townships: tuple[Township, ...]) -> dict[str, tuple[Township, ...]]:
    counties: dict[str, list[Township]] = {}
    for township in townships:
        counties.setdefault(township.county, []).append(township)
    return {county: tuple(rows) for county, rows in counties.items()}


def air_region(county: str, township: str, townships: tuple[Township, ...]) -> str | None:
    if not any(item.county == county and item.name == township for item in townships):
        return None
    return next((region for region, counties in AIR_REGION_COUNTIES.items() if county in counties), None)
