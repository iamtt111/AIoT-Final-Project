from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import Client, TestCase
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
