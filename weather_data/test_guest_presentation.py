from django.test import SimpleTestCase

from .guest_presentation import group_guest_results
from .templatetags.guest_results import assistant_format


class GuestPresentationTests(SimpleTestCase):
    def test_overlapping_forecasts_choose_more_specific_interval(self):
        stop = {"start_time": "2026-12-20T09:00:00+08:00", "end_time": "2026-12-20T10:00:00+08:00"}
        base = {"key": "precipitation_probability", "source": "中央氣象署", "published_at": "2026-12-19T17:00:00+08:00", "limitations": []}
        values = [{**base, "value": 30, "valid_from": "2026-12-20T06:00:00+08:00", "valid_until": "2026-12-20T18:00:00+08:00"},
                  {**base, "value": 20, "valid_from": "2026-12-20T09:00:00+08:00", "valid_until": "2026-12-20T12:00:00+08:00"}]
        groups = group_guest_results([{"stop": stop, "values": values}])[0]["metric_groups"]
        self.assertEqual([r["value"] for r in groups[0]["readings"]], [20])
    def test_groups_metric_and_clips_to_trip_without_losing_distinct_values(self):
        stop = {"start_time": "2026-12-20T05:30:00+08:00", "end_time": "2026-12-20T08:30:00+08:00"}
        base = {"key": "precipitation_probability", "source": "中央氣象署", "location": "臺北市", "published_at": "2026-12-19T17:00:00+08:00", "limitations": []}
        values = [{**base, "value": 100, "valid_from": "2026-12-20T03:00:00+08:00", "valid_until": "2026-12-20T06:00:00+08:00"},
                  {**base, "value": 90, "valid_from": "2026-12-20T06:00:00+08:00", "valid_until": "2026-12-20T09:00:00+08:00"}]
        result = group_guest_results([{"stop": stop, "values": values}])[0]
        self.assertEqual(len(result["metric_groups"]), 1)
        readings = result["metric_groups"][0]["readings"]
        self.assertEqual([(row["start"], row["end"], row["value"]) for row in readings],
                         [("12/20 05:30", "12/20 06:00", 100), ("12/20 06:00", "12/20 08:30", 90)])
        self.assertEqual(len(result["sources"]), 1)

    def test_assistant_format_escapes_html_and_formats_bullets(self):
        html = assistant_format("### 提醒\n- **帶傘**\n- <script>alert(1)</script>")
        self.assertIn("<h4>提醒</h4>", html)
        self.assertIn("<li><strong>帶傘</strong></li>", html)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
