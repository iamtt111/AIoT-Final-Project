from datetime import timedelta
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, TestCase
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from .views import display_forecasts


class SharedLayoutTests(TestCase):
    def test_history_template_renders_icons_and_saved_trip_without_template_syntax(self):
        saved = SimpleNamespace(pk=1, created_at=timezone.now(), payload={"confirmed": [{"place_name": "臺中車站"}], "turns": ["明天去臺中車站"]})
        trip = SimpleNamespace(pk=2, name="週末行程", current_segments=[])
        for context in ({"saved_experiences": [], "itineraries": []},
                        {"saved_experiences": [saved], "itineraries": [trip]}):
            html = render_to_string("weather_data/itinerary_list.html", context)
            self.assertNotIn("{%", html)
            self.assertNotIn("{{", html)
            self.assertIn('<svg class="history-icon', html)
        self.assertIn("臺中車站", html)
        self.assertIn("週末行程", html)

    def test_forecast_preview_requires_full_coverage_and_is_separate_from_decisions(self):
        now = timezone.now()
        segment = SimpleNamespace(start_time=now + timedelta(hours=2), end_time=now + timedelta(hours=4))
        base = {"data_kind": "forecast", "source_name": "中央氣象署", "source_type": "cwa:week",
                "published_at": now, "pk": 1, "values": {"temperature": 20}}
        partial = SimpleNamespace(**base, valid_from=now, valid_until=now + timedelta(hours=3))
        full = SimpleNamespace(**{**base, "pk": 2, "values": {"temperature": 21}},
                               valid_from=now, valid_until=now + timedelta(hours=6))
        result = display_forecasts(segment, [partial, full])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["value"], 21)
        self.assertEqual(result[0]["snapshot"], full)

    def test_public_pages_offer_accessible_layout_and_static_styles(self):
        for name in ("login", "register"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, 'name="viewport"')
                self.assertContains(response, 'href="#main-content"')
                self.assertContains(response, 'lang="zh-Hant"')
                self.assertContains(response, "/static/weather_data/site.css")
        self.assertIsNotNone(finders.find("weather_data/site.css"))

    def test_authenticated_navigation_and_csrf_protected_logout(self):
        user = get_user_model().objects.create_user(username="ui-user", password="test-password")
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        response = client.get(reverse("itinerary-list"))
        self.assertContains(response, reverse("itinerary-list"))
        self.assertContains(response, "登出")
        self.assertEqual(client.post(reverse("logout")).status_code, 403)

    def test_invalid_login_keeps_accessible_error_and_input(self):
        response = self.client.post(reverse("login"), {"username": "unknown-user", "password": "wrong"})
        self.assertContains(response, "unknown-user")
        self.assertContains(response, 'class="errorlist')

    def test_results_display_values_and_reasons_without_raw_dictionary_or_duplicates(self):
        user = get_user_model().objects.create_user(username="results-user")
        decision = {"rule_id": "uv-protection", "rule_version": "1", "limitations": ["原因", "額外限制"],
                    "evidence": {"result": {"aspect": "uv", "status": "unavailable", "reason": "原因"},
                                 "rule": {}, "subject": {}, "snapshot": {"source_name": "中央氣象署",
                                 "source_type": "forecast", "spatial_reference": "臺中市", "values": {"uv_index": 3}}}}
        html = render_to_string("weather_data/itinerary_results.html", {"user": user, "itinerary": {"pk": 1},
            "summary": {"reminders": [], "unavailable": []}, "segments": [{"segment": {}, "decisions": [decision],
            "snapshots": [{"values": {"precipitation_probability": 0}}], "observations": []}]})
        self.assertEqual(html.count("<p>原因</p>"), 1)
        self.assertIn("額外限制", html)
        self.assertIn("紫外線指數：3", html)
        self.assertIn("降雨機率：0%", html)
        self.assertNotIn("'uv_index'", html)
