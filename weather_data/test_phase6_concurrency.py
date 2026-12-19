from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, close_old_connections
from django.test import TransactionTestCase
from django.utils import timezone

from .feedback import generate_candidates, resolve_candidate, save_feedback
from .models import Itinerary, ItinerarySegment, PreferenceVersion
from .preferences import save_current_preference


class Phase6ConcurrencyTests(TransactionTestCase):
    def test_simultaneous_acceptance_never_creates_duplicate_preference_versions(self):
        user = get_user_model().objects.create_user(username="concurrent-feedback")
        values = {"rain_tolerance": "normal", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"}
        save_current_preference(user, values, None)
        now = timezone.now()
        for i in range(3):
            trip = Itinerary.objects.create(user=user, name=str(i))
            ItinerarySegment.objects.create(itinerary=trip, place_name="test", start_time=now-timedelta(hours=2), end_time=now-timedelta(hours=1), activity_type="walk", outdoor_exposure="outdoor")
            save_feedback(user, trip, {"weather_match": "match", "usefulness": "useful", "comment": "", **values, "thermal_preference": "cold"}, 0)
        candidate = generate_candidates(user)[0]
        barrier = Barrier(2)

        def accept():
            close_old_connections()
            try:
                local_user = get_user_model().objects.get(pk=user.pk)
                barrier.wait(timeout=10)
                try:
                    return resolve_candidate(local_user, candidate.pk, "accept").status
                except (ValidationError, IntegrityError, OperationalError):
                    return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: accept(), range(2)))
        self.assertLessEqual(outcomes.count("accepted"), 1)
        self.assertLessEqual(PreferenceVersion.objects.filter(user=user).count(), 2)
