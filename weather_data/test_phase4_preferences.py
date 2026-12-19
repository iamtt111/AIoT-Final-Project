from django.contrib.auth import get_user_model
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import IntegrityError, OperationalError, close_old_connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from .models import CurrentPreference, PreferenceVersion
from .preferences import save_current_preference, deactivate_current_preference


VALUES = {"rain_tolerance": "normal", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"}


class PreferenceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="user", password="password")
        self.other = get_user_model().objects.create_user(username="other", password="password")

    def test_versions_deactivation_and_stale_update(self):
        first = save_current_preference(self.user, VALUES, None)
        second = save_current_preference(self.user, VALUES, first.version)
        with self.assertRaises(ValueError):
            save_current_preference(self.user, VALUES, first.version)
        deactivate_current_preference(self.user, second.version)
        self.assertIsNone(CurrentPreference.objects.get(user=self.user).preference)
        with self.assertRaises(ValueError):
            save_current_preference(self.user, VALUES, second.version)
        third = save_current_preference(self.user, VALUES, None)
        self.assertEqual(third.version, 3)
        self.assertEqual(PreferenceVersion.objects.filter(user=self.user).count(), 3)

    def test_page_requires_login_and_valid_choices_are_isolated(self):
        self.assertEqual(self.client.get(reverse("preferences")).status_code, 302)
        self.client.force_login(self.user)
        response = self.client.post(reverse("preferences"), {**VALUES, "rain_tolerance": "invalid"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PreferenceVersion.objects.count(), 0)
        self.assertEqual(self.client.post(reverse("preferences"), VALUES).status_code, 302)
        self.client.force_login(self.other)
        self.assertContains(self.client.get(reverse("preferences")), "目前沒有啟用中的偏好")
        self.assertEqual(self.client.post(reverse("preference-deactivate"), {"version": "1"}).status_code, 409)
        self.assertIsNotNone(CurrentPreference.objects.get(user=self.user).preference)


class PreferenceConcurrencyTests(TransactionTestCase):
    def test_simultaneous_updates_do_not_overwrite_version(self):
        user = get_user_model().objects.create_user(username="concurrent")
        initial = save_current_preference(user, VALUES, None)
        barrier = Barrier(2)

        def update():
            close_old_connections()
            try:
                local_user = get_user_model().objects.get(pk=user.pk)
                barrier.wait(timeout=10)
                try:
                    return save_current_preference(local_user, VALUES, initial.version).version
                except (ValueError, IntegrityError, OperationalError):
                    return None
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: update(), range(2)))
        self.assertLessEqual(sum(value is not None for value in results), 1)
        self.assertEqual(PreferenceVersion.objects.filter(user=user).count(), 1 + sum(value is not None for value in results))
        current = CurrentPreference.objects.get(user=user).preference
        self.assertIn(current.version, (1, 2))
