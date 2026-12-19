from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .feedback import generate_candidates, resolve_candidate, save_feedback
from .feedback_forms import FeedbackForm
from .models import FeedbackVersion, Itinerary, ItinerarySegment, PreferenceCandidate, SegmentDecision
from .preferences import save_current_preference, deactivate_current_preference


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
        self.assertEqual(client.post(reverse("candidate-generate"), {}).status_code, 403)

    def test_versions_and_explicit_direction_only(self):
        for index in range(3):
            trip = self.trip(str(index))
            save_feedback(self.user, trip, {**VALUES, "thermal_preference": "", "comment": "很冷", "usefulness": "not_useful"}, 0)
        self.assertEqual(generate_candidates(self.user), [])
        trip = self.trip("edit")
        first = save_feedback(self.user, trip, VALUES, 0)
        with self.assertRaises(ValidationError):
            save_feedback(self.user, trip, VALUES, 0)
        second = save_feedback(self.user, trip, {**VALUES, "comment": "修改"}, 1)
        self.assertEqual((first.version, second.version), (1, 2))
        self.assertEqual(first.segment_evidence[0]["segment_id"], trip.segments.get().pk)

    def test_candidate_threshold_dedup_reject_and_evidence_change(self):
        trips = [self.trip(str(i)) for i in range(3)]
        for trip in trips[:2]:
            save_feedback(self.user, trip, VALUES, 0)
        self.assertEqual(generate_candidates(self.user), [])
        extra = trips[0].segments.first()
        extra.pk = None
        extra.save()
        # Updating feedback records both stations but still counts one itinerary.
        save_feedback(self.user, trips[0], VALUES, 1)
        self.assertEqual(generate_candidates(self.user), [])
        save_feedback(self.user, trips[2], VALUES, 0)
        candidate = generate_candidates(self.user)[0]
        self.assertEqual(len(candidate.evidence), 3)
        self.assertEqual(generate_candidates(self.user), [])
        resolve_candidate(self.user, candidate.pk, "reject")
        self.assertEqual(generate_candidates(self.user), [])
        self.assertEqual(self.user.current_preference.preference_id, self.pref.pk)
        save_feedback(self.user, trips[2], {**VALUES, "comment": "更新"}, 1)
        self.assertEqual(len(generate_candidates(self.user)), 1)

    @override_settings(FEEDBACK_CANDIDATE_THRESHOLD=2)
    def test_conflicts_and_accept_stale_or_inactive(self):
        for i, direction in enumerate(("cold", "cold", "hot", "hot")):
            save_feedback(self.user, self.trip(str(i)), {**VALUES, "thermal_preference": direction}, 0)
        self.assertEqual(generate_candidates(self.user), [])
        # One direction reaches threshold only after changing the latest feedback.
        first = Itinerary.objects.get(user=self.user, name="3")
        save_feedback(self.user, first, {**VALUES, "thermal_preference": ""}, 1)
        candidate = generate_candidates(self.user)[0]
        updated = save_current_preference(self.user, PREF, self.pref.version)
        result = resolve_candidate(self.user, candidate.pk, "accept")
        self.assertEqual(result.status, "stale")
        self.user.refresh_from_db()
        self.assertEqual(self.user.current_preference.preference_id, updated.pk)
        deactivate_current_preference(self.user, updated.version)
        self.assertEqual(generate_candidates(self.user), [])

    def test_accept_creates_one_version_and_ownership(self):
        first_trip = None
        for i in range(3):
            trip = self.trip(str(i))
            first_trip = first_trip or trip
            save_feedback(self.user, trip, VALUES, 0)
        assert first_trip is not None
        original = SegmentDecision.objects.create(segment=first_trip.segments.first(), preference=self.pref, rule_id="protection", rule_version="1", evidence={"result": {"priority": "protection", "code": "uv-protection"}}, limitations=["original"])
        candidate = generate_candidates(self.user)[0]
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(reverse("candidate-action", args=[candidate.pk]), {"action": "accept"}).status_code, 404)
        saved = resolve_candidate(self.user, candidate.pk, "accept")
        self.assertEqual(saved.applied_preference.thermal_preference, "cold")
        self.assertEqual(saved.applied_preference.version, 2)
        with self.assertRaises(ValidationError):
            resolve_candidate(self.user, candidate.pk, "accept")
        self.assertEqual(PreferenceCandidate.objects.count(), 1)
        self.assertEqual(FeedbackVersion.objects.count(), 3)
        original.refresh_from_db()
        self.assertEqual(original.evidence["result"]["priority"], "protection")
        self.assertEqual(original.preference_id, self.pref.pk)
        self.assertEqual(original.limitations, ["original"])

    @override_settings(FEEDBACK_CANDIDATE_THRESHOLD=2)
    def test_new_conflicting_evidence_invalidates_pending_candidate_before_acceptance(self):
        for i in range(2):
            save_feedback(self.user, self.trip(f"cold-{i}"), VALUES, 0)
        candidate = generate_candidates(self.user)[0]
        for i in range(2):
            save_feedback(self.user, self.trip(f"hot-{i}"), {**VALUES, "thermal_preference": "hot"}, 0)
        result = resolve_candidate(self.user, candidate.pk, "accept")
        self.assertEqual(result.status, "stale")
        self.assertIsNone(result.applied_preference_id)

    def test_feedback_pages_and_candidate_acceptance_flow(self):
        self.client.force_login(self.user)
        for i in range(3):
            trip = self.trip(f"行程{i}")
            url = reverse("feedback-edit", args=[trip.pk])
            self.assertContains(self.client.get(url), "不會自動改變偏好")
            invalid = self.client.post(url, {**VALUES, "comment": "保留此意見", "version": 0, "weather_match": ""})
            self.assertEqual(invalid.status_code, 200)
            self.assertContains(invalid, "保留此意見")
            self.assertFalse(trip.feedback_versions.exists())
            self.assertEqual(self.client.post(url, {**VALUES, "version": 0}).status_code, 302)
            self.assertContains(self.client.get(url), "目前回饋版本：1")
            duplicate = self.client.post(url, {**VALUES, "version": 0})
            self.assertContains(duplicate, "回饋已變更")
        self.assertEqual(self.client.post(reverse("candidate-generate")).status_code, 302)
        candidate = PreferenceCandidate.objects.get(user=self.user)
        page = self.client.get(reverse("candidate-list"))
        self.assertContains(page, "行程0")
        self.assertContains(page, "較怕冷")
        self.assertEqual(self.client.post(reverse("candidate-action", args=[candidate.pk]), {"action": "accept"}).status_code, 302)
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "accepted")
        self.assertEqual(candidate.applied_preference.thermal_preference, "cold")

    def test_edited_itinerary_invalidates_feedback_evidence(self):
        trips = [self.trip(str(i)) for i in range(3)]
        for trip in trips:
            save_feedback(self.user, trip, VALUES, 0)
        candidate = generate_candidates(self.user)[0]
        trips[0].segments.update(is_current=False)
        now = timezone.now()
        ItinerarySegment.objects.create(itinerary=trips[0], place_name="new", start_time=now-timedelta(hours=2), end_time=now-timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
        result = resolve_candidate(self.user, candidate.pk, "accept")
        self.assertEqual(result.status, "stale")
        self.assertIsNone(result.applied_preference_id)

    def test_candidate_action_rejects_missing_csrf(self):
        for i in range(3):
            save_feedback(self.user, self.trip(str(i)), VALUES, 0)
        candidate = generate_candidates(self.user)[0]
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse("candidate-action", args=[candidate.pk]), {"action": "accept"}).status_code, 403)

    def test_new_detailed_direction_generates_and_applies_candidate(self):
        for i in range(3):
            save_feedback(self.user, self.trip(str(i)), {**VALUES, "thermal_preference": "", "rain_tolerance": "umbrella"}, 0)
        candidate = generate_candidates(self.user)[0]
        self.assertEqual(candidate.proposed_value, "umbrella")
        self.assertEqual(resolve_candidate(self.user, candidate.pk, "accept").applied_preference.rain_tolerance, "umbrella")
