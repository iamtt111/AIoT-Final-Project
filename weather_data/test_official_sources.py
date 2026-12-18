import io
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError

from django.test import SimpleTestCase

from .official_sources import SourceError, fetch_configured_dataset, fetch_dataset, fetch_latest_forecast, fetch_moenv_pages, optional_number, parse_aqi, parse_cwa_forecast, parse_forecast, parse_moenv_records


class SourceTransportTests(SimpleTestCase):
    def test_cwa_preserves_point_and_interval_without_inventing_coverage(self):
        payload = {"success": "true", "records": {"Locations": [{"LocationsName": "臺中市", "Location": [{"LocationName": "中區", "WeatherElement": [{"ElementName": "溫度", "Time": [{"DataTime": "2026-12-18T10:00:00+08:00", "ElementValue": [{"Temperature": "20"}]}]}, {"ElementName": "降雨機率", "Time": [{"StartTime": "2026-12-18T10:00:00+08:00", "EndTime": "2026-12-18T13:00:00+08:00", "ElementValue": []}]}]}]}]}}
        records = parse_cwa_forecast(payload)
        self.assertEqual(len(records), 2)
        self.assertNotIn("EndTime", records[0]["time"])
        self.assertIsNone(records[0]["valid_until"])
        self.assertEqual(records[1]["valid_until"].hour, 13)
        self.assertEqual(records[1]["time"]["ElementValue"], [])

    def test_cwa_rejects_missing_time_and_error_response(self):
        with self.assertRaises(SourceError):
            parse_cwa_forecast({"success": "false"})
        with self.assertRaises(SourceError):
            parse_cwa_forecast({"success": "true", "records": {"Locations": [{"LocationsName": "臺中市", "Location": [{"LocationName": "中區", "WeatherElement": [{"ElementName": "溫度", "Time": [{"ElementValue": []}]}]}]}]}})

    @patch.dict("os.environ", {"CWA_API_KEY": "dummy-key", "SOURCE_TIMEOUT_SECONDS": "5", "SOURCE_MAX_ATTEMPTS": "3"}, clear=True)
    @patch("weather_data.official_sources.fetch_dataset", return_value={})
    def test_environment_config_is_used(self, mocked):
        fetch_configured_dataset("cwa:新北市:short")
        mocked.assert_called_once_with("cwa:新北市:short", "dummy-key", timeout=5, attempts=3)

    @patch.dict("os.environ", {"SOURCE_TIMEOUT_SECONDS": "nan"}, clear=True)
    def test_invalid_configuration_is_rejected(self):
        with self.assertRaises(SourceError):
            fetch_configured_dataset("moenv_aqi")

    def test_forecast_preserves_actual_period_and_missing_pollutant(self):
        payload = {"records": [{"Area": "中部", "ForecastDate": "2026-12-19", "TimePeriod": "全日", "MajorPollutant": ""}]}
        records = parse_moenv_records(payload, {"area", "forecastdate", "timeperiod"})
        self.assertEqual(records[0]["timeperiod"], "全日")
        self.assertEqual(records[0]["majorpollutant"], "")
        self.assertIsNone(optional_number(""))

    def test_invalid_response_is_not_silently_accepted(self):
        with self.assertRaises(SourceError):
            parse_moenv_records({"records": [{"sitename": "測站"}]}, {"sitename", "publishtime"})
        with self.assertRaises(SourceError):
            optional_number("not-a-number")

    def test_aqi_missing_values_are_preserved(self):
        result = parse_aqi({"records": [{"sitename": "測站", "siteid": "1", "pollutant": "PM2.5", "publishtime": "2026/12/18 10:00:00", "latitude": "24.1", "longitude": "120.6", "aqi": ""}]})
        self.assertIsNone(result[0]["aqi"])
        self.assertEqual(result[0]["latitude"], 24.1)
        self.assertEqual(result[0]["siteid"], "1")
        self.assertEqual(result[0]["pollutant"], "PM2.5")
        self.assertEqual(result[0]["published_at"].utcoffset().total_seconds(), 8 * 3600)

    def test_aqi_rejects_invalid_numeric_data_and_time(self):
        row = {"sitename": "測站", "siteid": "1", "publishtime": "2026/12/18 10:00:00", "latitude": "24.1", "longitude": "120.6", "aqi": "-1"}
        with self.assertRaises(SourceError):
            parse_aqi({"records": [row]})
        with self.assertRaises(SourceError):
            parse_aqi({"records": [row | {"aqi": "30", "publishtime": "not-a-date"}]})

    def test_forecast_does_not_invent_missing_fourth_day(self):
        result = parse_forecast({"records": [{"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 10:30", "aqi": "55", "majorpollutant": ""}]})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["forecastdate"], "2026-12-19")
        self.assertEqual(result[0]["aqi"], 55)
        self.assertEqual(result[0]["published_at"].utcoffset().total_seconds(), 8 * 3600)

    def test_forecast_rejects_invalid_area_date_or_period(self):
        row = {"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 10:30", "aqi": "55", "majorpollutant": ""}
        for change in ({"area": ""}, {"forecastdate": "not-a-date"}, {"timeperiod": ""}):
            with self.subTest(change=change), self.assertRaises(SourceError):
                parse_forecast({"records": [row | change]})

    @patch("weather_data.official_sources.urlopen")
    def test_success_and_cwa_authorization_query(self, mocked):
        mocked.return_value.__enter__.return_value = io.BytesIO(b'{"records": []}')
        self.assertEqual(fetch_dataset("cwa:新北市:short", "dummy-key"), {"records": []})
        request = mocked.call_args.args[0]
        self.assertIn("Authorization=dummy-key", request.full_url)
        self.assertIn("F-D0047-069?", request.full_url)

    def test_cwa_file_includes_issue_time(self):
        payload = {"cwaopendata": {"Dataset": {"DatasetInfo": {"IssueTime": "2026-12-18T11:30:00+08:00"}, "Locations": {"LocationsName": "新北市", "Location": [{"LocationName": "板橋區", "Latitude": "25.01", "Longitude": "121.46", "WeatherElement": [{"ElementName": "溫度", "Time": [{"DataTime": "2026-12-18T12:00:00+08:00", "ElementValue": {"Temperature": "20"}}]}]}]}}}}
        record = parse_cwa_forecast(payload)[0]
        self.assertEqual(record["published_at"].isoformat(), "2026-12-18T11:30:00+08:00")
        self.assertEqual(record["latitude"], 25.01)
        self.assertEqual(record["time"]["ElementValue"], [{"Temperature": "20"}])

    @patch("weather_data.official_sources.urlopen")
    def test_moenv_v2_list_response_is_normalized(self, mocked):
        mocked.return_value.__enter__.return_value = io.BytesIO(b'[{"sitename": "example"}]')
        self.assertEqual(fetch_dataset("moenv_aqi", "dummy-key"), {"records": [{"sitename": "example"}]})

    @patch("weather_data.official_sources.fetch_dataset")
    def test_moenv_pagination_is_bounded_and_never_returns_truncated_data(self, mocked):
        mocked.side_effect = [{"records": [{}] * 1000}, {"records": [{}]}]
        self.assertEqual(len(fetch_moenv_pages("moenv_forecast", "dummy-key")["records"]), 1001)
        self.assertEqual(mocked.call_args.kwargs["offset"], 1000)
        mocked.side_effect = None
        mocked.return_value = {"records": [{}] * 1000}
        with self.assertRaises(SourceError):
            fetch_moenv_pages("moenv_forecast", "dummy-key", max_pages=1)

    @patch("weather_data.official_sources.fetch_dataset")
    def test_forecast_uses_latest_complete_release(self, mocked):
        latest = {"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 16:30", "aqi": "55", "majorpollutant": ""}
        old = latest | {"publishtime": "2026-12-18 10:30"}
        mocked.return_value = {"records": [latest, latest, old]}
        self.assertEqual(len(fetch_latest_forecast("dummy-key")), 2)
        self.assertTrue(mocked.call_args.kwargs["sort_by_publish_time"])

    @patch("weather_data.official_sources.fetch_dataset")
    def test_forecast_fails_instead_of_accepting_truncated_release(self, mocked):
        row = {"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 16:30", "aqi": "55", "majorpollutant": ""}
        mocked.return_value = {"records": [row] * 1000}
        with self.assertRaises(SourceError):
            fetch_latest_forecast("dummy-key", max_pages=1)

    @patch("weather_data.official_sources.fetch_dataset")
    def test_forecast_rejects_out_of_order_release(self, mocked):
        row = {"area": "中部", "forecastdate": "2026-12-19", "timeperiod": "全日", "publishtime": "2026-12-18 16:30", "aqi": "55", "majorpollutant": ""}
        mocked.return_value = {"records": [row, row | {"publishtime": "2026-12-18 10:30"}, row]}
        with self.assertRaises(SourceError):
            fetch_latest_forecast("dummy-key")

    @patch("weather_data.official_sources.urlopen")
    def test_api_key_not_exposed_by_errors(self, mocked):
        mocked.side_effect = HTTPError("https://example.invalid/?api_key=dummy-key", 403, "secret", Message(), None)
        with self.assertRaises(SourceError) as error:
            fetch_dataset("moenv_aqi", "dummy-key")
        self.assertNotIn("dummy-key", str(error.exception))

    @patch("weather_data.official_sources.time.sleep")
    @patch("weather_data.official_sources.urlopen")
    def test_retry_is_bounded(self, mocked, sleep):
        mocked.side_effect = TimeoutError()
        with self.assertRaises(SourceError):
            fetch_dataset("moenv_forecast", "dummy-key", attempts=2)
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(sleep.call_count, 1)
