from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import shapefile
from django.test import SimpleTestCase
from shapely.geometry import Polygon

from .geography import DBF_NAME, GeographyError, Township, TownshipBoundary, air_region, load_townships, locate_twd97, townships_by_county, validate_position, wgs84_to_twd97
from .forms import LocationChoiceForm
from .official_sources import SourceError


class GeographyCatalogTests(SimpleTestCase):
    def archive(self, path, rows):
        shp, shx, dbf = BytesIO(), BytesIO(), BytesIO()
        writer = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.NULL)
        for field in ("COUNTYNAME", "TOWNNAME", "TOWNCODE"):
            writer.field(field, "C", size=60)
        for row in rows:
            writer.null()
            writer.record(*row)
        writer.close()
        with ZipFile(path, "w") as archive:
            archive.writestr(DBF_NAME, dbf.getvalue())

    def test_catalog_groups_townships_by_county(self):
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "boundaries.zip"
            self.archive(archive, [("臺中市", "南區", "1"), ("臺北市", "中正區", "2")])
            groups = townships_by_county(load_townships(archive))
        self.assertEqual([row.name for row in groups["臺中市"]], ["南區"])
        self.assertEqual([row.name for row in groups["臺北市"]], ["中正區"])

    def test_form_rejects_township_from_a_different_county(self):
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "boundaries.zip"
            self.archive(archive, [("臺中市", "南區", "1"), ("臺北市", "中正區", "2")])
            townships = load_townships(archive)
        valid = LocationChoiceForm({"county": "臺中市", "township": "南區"}, townships=townships)
        invalid = LocationChoiceForm({"county": "臺北市", "township": "南區"}, townships=townships)
        self.assertTrue(valid.is_valid())
        self.assertFalse(invalid.is_valid())
        self.assertIn("township", invalid.errors)

    def test_coordinates_must_be_provided_together(self):
        towns = (Township("臺中市", "南區", "1"),)
        form = LocationChoiceForm({"county": "臺中市", "township": "南區", "latitude": "24.1"}, townships=towns)
        self.assertFalse(form.is_valid())
        self.assertIn("緯度與經度必須同時填寫", str(form.errors))

    @patch("weather_data.views.station_preview")
    @patch("weather_data.views.load_townships")
    def test_coordinates_are_not_silently_replaced_with_representative_point(self, load, preview):
        load.return_value = (Township("臺中市", "南區", "1"),)
        response = self.client.get("/locations/", {"county": "臺中市", "township": "南區", "latitude": "24.1", "longitude": "120.6", "accuracy": "10"})
        self.assertContains(response, "定位資料請使用頁面上的定位按鈕提交")
        preview.assert_not_called()

    @patch("weather_data.views.station_preview")
    @patch("weather_data.views.validate_position", return_value="valid")
    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships")
    def test_verified_location_is_used_for_station(self, load, boundaries, validate, preview):
        load.return_value = (Township("臺中市", "南區", "1"),)
        preview.return_value = {"error": "測試結果"}
        response = self.client.post("/locations/", {"county": "臺中市", "township": "南區", "latitude": "24.1", "longitude": "120.6", "accuracy": "10"})
        self.assertContains(response, "測試結果")
        preview.assert_called_once_with("臺中市", "南區", (24.1, 120.6))

    @patch("weather_data.views.station_preview")
    @patch("weather_data.views.validate_position", return_value="unknown")
    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships")
    def test_uncertain_boundary_shows_station_with_warning(self, load, boundaries, validate, preview):
        load.return_value = (Township("臺中市", "南區", "1"),)
        preview.return_value = {"error": "測試來源結果"}
        response = self.client.post("/locations/", {"county": "臺中市", "township": "南區", "latitude": "24.1", "longitude": "120.6", "accuracy": "10"})
        self.assertContains(response, "可能跨越行政區邊界")
        self.assertContains(response, "僅為目前位置附近的測站資訊")
        preview.assert_called_once_with("臺中市", "南區", (24.1, 120.6))

    @patch("weather_data.views.station_preview")
    @patch("weather_data.views.validate_position", return_value="mismatch")
    @patch("weather_data.views.load_boundaries", return_value=())
    @patch("weather_data.views.load_townships")
    def test_mismatch_shows_station_with_warning(self, load, boundaries, validate, preview):
        load.return_value = (Township("臺中市", "南區", "1"),)
        preview.return_value = {"error": "測試來源結果"}
        response = self.client.post("/locations/", {"county": "臺中市", "township": "南區", "latitude": "24.1", "longitude": "120.6", "accuracy": "10"})
        self.assertContains(response, "與選擇的行政區不一致")
        preview.assert_called_once_with("臺中市", "南區", (24.1, 120.6))

    def test_position_validation_handles_boundary_and_mismatch(self):
        boundary = TownshipBoundary("臺中市", "南區", Polygon([(120.5, 24), (120.7, 24), (120.7, 24.2), (120.5, 24.2)]))
        def validate(longitude):
            return validate_position((boundary,), county="臺中市", township="南區", latitude=24.1, longitude=longitude, accuracy=10)
        self.assertEqual(validate(120.6), "valid")
        self.assertEqual(validate(120.7), "unknown")
        self.assertEqual(validate(120.8), "mismatch")

    def test_air_region_requires_valid_matching_administrative_area(self):
        townships = (Township("臺中市", "南區", "1"), Township("金門縣", "金城鎮", "2"))
        self.assertEqual(air_region("臺中市", "南區", townships), "中部")
        self.assertIsNone(air_region("臺中市", "金城鎮", townships))
        self.assertIsNone(air_region("金門縣", "金城鎮", townships))

    def test_boundary_lookup_preserves_ambiguity_and_rejects_invalid_points(self):
        first = TownshipBoundary("縣甲", "鄉甲", Polygon([(0, 0), (1, 0), (1, 1), (0, 1)]))
        second = TownshipBoundary("縣甲", "鄉乙", Polygon([(1, 0), (2, 0), (2, 1), (1, 1)]))
        boundaries = (first, second)
        self.assertEqual(locate_twd97(boundaries, latitude=0.5, longitude=0.5), {("縣甲", "鄉甲")})
        self.assertEqual(locate_twd97(boundaries, latitude=0.5, longitude=1), {("縣甲", "鄉甲"), ("縣甲", "鄉乙")})
        self.assertEqual(locate_twd97(boundaries, latitude=float("nan"), longitude=1), set())

    def test_explicit_wgs84_conversion_reports_accuracy_and_rejects_outside_area(self):
        latitude, longitude, accuracy = wgs84_to_twd97(latitude=24.1, longitude=120.6)
        self.assertAlmostEqual(latitude, 24.1, places=3)
        self.assertAlmostEqual(longitude, 120.6, places=3)
        self.assertGreaterEqual(accuracy, 0)
        with self.assertRaises(GeographyError):
            wgs84_to_twd97(latitude=0, longitude=0)

    def test_duplicate_or_unavailable_catalog_is_rejected(self):
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "boundaries.zip"
            with self.assertRaises(GeographyError):
                load_townships(archive)
            self.archive(archive, [("臺中市", "南區", "1"), ("臺中市", "南區", "2")])
            with self.assertRaises(GeographyError):
                load_townships(archive)

    @patch("weather_data.views.load_townships")
    def test_view_uses_catalog_and_rejects_mismatched_selection(self, load):
        load.return_value = (Township("臺中市", "南區", "1"), Township("臺北市", "中正區", "2"))
        response = self.client.get("/locations/", {"county": "臺北市", "township": "南區"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("township", response.context["form"].errors)
        self.assertContains(response, "中正區")

    @patch("weather_data.views.load_townships", side_effect=GeographyError("missing"))
    def test_view_reports_missing_data(self, load):
        self.assertEqual(self.client.get("/locations/").status_code, 503)

    @patch("weather_data.views.station_preview")
    @patch("weather_data.views.load_townships")
    def test_valid_selection_shows_station_result(self, load, preview):
        from datetime import datetime, timezone
        from .stations import Station
        load.return_value = (Township("臺中市", "太平區", "1"),)
        preview.return_value = {"station": Station("1", "測試站", 24.1, 120.7, datetime(2026, 12, 18, tzinfo=timezone.utc), 42),
                                "distance": 1.5, "latitude": 24.1, "longitude": 120.7}
        response = self.client.get("/locations/", {"county": "臺中市", "township": "太平區"})
        self.assertContains(response, "測試站")
        self.assertContains(response, "新鮮度及可接受距離尚未確認")
        preview.assert_called_once_with("臺中市", "太平區")

    @patch("weather_data.views.fetch_configured_dataset", side_effect=SourceError("secret"))
    def test_source_failure_is_safe(self, fetch):
        from .views import station_preview
        result = station_preview("臺中市", "太平區")
        self.assertIn("無法取得", result["error"])
        self.assertNotIn("secret", result["error"])
