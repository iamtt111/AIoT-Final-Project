from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse


class AccountTests(TestCase):
    def test_csrf_rejects_unsafe_requests(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(reverse("register"), {}).status_code, 403)
        user = get_user_model().objects.create_user(username="csrf", password="password")
        client.force_login(user)
        for name in ("logout", "preferences", "preference-deactivate", "itinerary-create"):
            self.assertEqual(client.post(reverse(name), {}).status_code, 403)

    def test_registration_and_duplicate(self):
        data = {"username": "traveler", "password1": "complex-password-482!", "password2": "complex-password-482!"}
        response = self.client.post(reverse("register"), data)
        self.assertRedirects(response, reverse("itinerary-list"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), get_user_model().objects.get(username="traveler").pk)
        self.client.post(reverse("logout"))
        response = self.client.post(reverse("register"), data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(get_user_model().objects.filter(username="traveler").count(), 1)

    def test_login_failure_success_and_logout(self):
        get_user_model().objects.create_user(username="traveler", password="complex-password-482!")
        response = self.client.post(reverse("login"), {"username": "traveler", "password": "wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        response = self.client.post(reverse("login"), {"username": "traveler", "password": "complex-password-482!"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.client.post(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)
