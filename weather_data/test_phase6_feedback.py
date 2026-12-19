from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .feedback import save_feedback
from .feedback_forms import FeedbackForm
from .models import Itinerary, ItinerarySegment
from .preferences import save_current_preference


PREF = {"rain_tolerance": "normal", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"}
VALUES = {"weather_match": "match", "usefulness": "useful", "comment": "", "rain_tolerance": "", "sun_protection_priority": "", "air_quality_sensitivity": "", "thermal_preference": "cold"}


class FeedbackTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="feedback-user")
        self.other = get_user_model().objects.create_user(username="feedback-other")
        self.pref = save_current_preference(self.user, PREF, None)

    def trip(self, name, *, owner=None, future=False):
        trip = Itinerary.objects.create(user=owner or self.user, name=name)
        now = timezone.now()
        start = now + timedelta(hours=1) if future else now - timedelta(hours=2)
        ItinerarySegment.objects.create(itinerary=trip, place_name="站點", start_time=start, end_time=start + timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        return trip

    def test_validated_form_and_completed_trip_access(self):
        self.assertFalse(FeedbackForm({"version": 0, "weather_match": "invalid", "usefulness": "useful"}).is_valid())
        future = self.trip("future", future=True)
        empty = Itinerary.objects.create(user=self.user, name="empty")
        foreign = self.trip("private", owner=self.other)
        url = reverse("feedback-edit", args=[foreign.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"version": 0}).status_code, 404)
        for trip in (future, empty):
            self.assertEqual(self.client.get(reverse("feedback-edit", args=[trip.pk])).status_code, 400)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse("feedback-edit", args=[self.trip("done").pk]), {}).status_code, 403)

    def test_feedback_versions(self):
        for index in range(3):
            trip = self.trip(str(index))
            save_feedback(self.user, trip, {**VALUES, "thermal_preference": "", "comment": "很冷", "usefulness": "not_useful"}, 0)
        trip = self.trip("edit")
        first = save_feedback(self.user, trip, VALUES, 0)
        with self.assertRaises(ValidationError):
            save_feedback(self.user, trip, VALUES, 0)
        second = save_feedback(self.user, trip, {**VALUES, "comment": "修改"}, 1)
        self.assertEqual((first.version, second.version), (1, 2))
        self.assertEqual(first.segment_evidence[0]["segment_id"], trip.segments.get().pk)
