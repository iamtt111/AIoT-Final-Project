"""行後回饋處理。"""

from datetime import datetime

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import FeedbackVersion, Itinerary

def completed_trip(itinerary, *, at=None):
    at = at or timezone.now()
    segments = list(itinerary.segments.filter(is_current=True))
    return bool(segments) and all(isinstance(s.start_time, datetime) and isinstance(s.end_time, datetime)
                                  and timezone.is_aware(s.start_time) and timezone.is_aware(s.end_time)
                                  and s.start_time < s.end_time <= at for s in segments)


@transaction.atomic
def save_feedback(user, itinerary, values, expected_version):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    itinerary = Itinerary.objects.select_for_update().get(pk=itinerary.pk, user=user)
    if not completed_trip(itinerary):
        raise ValidationError("行程尚未完成或沒有有效站點")
    latest = itinerary.feedback_versions.order_by("-version").first()
    if (latest.version if latest else 0) != expected_version:
        raise ValidationError("回饋已變更，請重新載入")
    segments = list(itinerary.segments.filter(is_current=True).order_by("id"))
    evidence = [{"segment_id": segment.pk, "place_name": segment.place_name,
                 "start_time": segment.start_time.isoformat(), "end_time": segment.end_time.isoformat(),
                 "decision_ids": list(segment.decisions.order_by("-id").values_list("id", flat=True)[:4])}
                for segment in segments]
    feedback = FeedbackVersion.objects.create(itinerary=itinerary, version=(latest.version if latest else 0) + 1,
        weather_match=values["weather_match"], usefulness=values["usefulness"], comment=values["comment"],
        directions={}, segment_evidence=evidence)
    return feedback
