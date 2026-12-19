from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, TestCase
from django.template.loader import render_to_string
from django.urls import reverse


class SharedLayoutTests(TestCase):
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
        self.assertContains(response, reverse("preferences"))
        self.assertContains(response, reverse("candidate-list"))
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
