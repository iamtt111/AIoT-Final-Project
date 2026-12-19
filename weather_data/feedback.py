"""行後回饋、固定規則與偏好候選處理。"""

import json
import os
from collections import defaultdict
from datetime import datetime

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .models import CurrentPreference, FeedbackVersion, Itinerary, PreferenceCandidate
from .preferences import PREFERENCE_CHOICES, save_current_preference

RULE_VERSION = "1"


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
        directions={key: values[key] for key in PREFERENCE_CHOICES if values.get(key)}, segment_evidence=evidence)
    for candidate in PreferenceCandidate.objects.filter(user=user, status="pending"):
        if any(item.get("itinerary_id") == itinerary.pk for item in candidate.evidence):
            candidate.status = "stale"
            candidate.resolved_at = timezone.now()
            candidate.save(update_fields=["status", "resolved_at"])
    return feedback


def _threshold():
    value = getattr(settings, "FEEDBACK_CANDIDATE_THRESHOLD", os.environ.get("FEEDBACK_CANDIDATE_THRESHOLD", "3"))
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or value < 2:
        raise ValidationError("候選門檻設定無效")
    return value


def feedback_is_current(feedback):
    current_ids = set(feedback.itinerary.segments.filter(is_current=True).values_list("id", flat=True))
    return completed_trip(feedback.itinerary) and current_ids == {item.get("segment_id") for item in feedback.segment_evidence}


@transaction.atomic
def generate_candidates(user):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    current = CurrentPreference.objects.select_for_update().filter(user=user).select_related("preference").first()
    if current is None or current.preference is None:
        return []
    threshold = _threshold()
    latest_ids = FeedbackVersion.objects.filter(itinerary__user=user).values("itinerary_id").annotate(last=Max("id")).values_list("last", flat=True)
    groups = defaultdict(list)
    for feedback in FeedbackVersion.objects.filter(id__in=latest_ids).select_related("itinerary").order_by("itinerary_id"):
        if not feedback_is_current(feedback) or not isinstance(feedback.directions, dict):
            continue
        for key, value in feedback.directions.items():
            if key in PREFERENCE_CHOICES and value in dict(PREFERENCE_CHOICES[key]):
                groups[(key, value)].append(feedback)
    qualifying = defaultdict(list)
    for (key, value), rows in groups.items():
        if len(rows) >= threshold:
            qualifying[key].append((value, rows))
    for candidate in PreferenceCandidate.objects.filter(user=user, status="pending"):
        choices = qualifying.get(candidate.preference_key, [])
        matching = len(choices) == 1 and choices[0][0] == candidate.proposed_value
        evidence_key = json.dumps([row.pk for row in choices[0][1]], separators=(",", ":")) if matching else ""
        if (not matching or evidence_key != candidate.evidence_key or candidate.base_preference_id != current.preference_id
                or candidate.threshold != threshold or candidate.rule_version != RULE_VERSION
                or getattr(current.preference, candidate.preference_key, None) == candidate.proposed_value):
            candidate.status = "stale"
            candidate.resolved_at = timezone.now()
            candidate.save(update_fields=["status", "resolved_at"])
    created = []
    for key, options in qualifying.items():
        if len(options) != 1:
            continue
        value, rows = options[0]
        if value == getattr(current.preference, key):
            continue
        evidence = [{"id": row.pk, "version": row.version, "itinerary_id": row.itinerary_id, "itinerary_name": row.itinerary.name} for row in rows]
        evidence_key = json.dumps([row.pk for row in rows], separators=(",", ":"))
        PreferenceCandidate.objects.filter(user=user, preference_key=key, status="pending").exclude(evidence_key=evidence_key).update(status="stale", resolved_at=timezone.now())
        candidate, is_new = PreferenceCandidate.objects.get_or_create(user=user, preference_key=key, proposed_value=value, evidence_key=evidence_key,
            defaults={"base_preference": current.preference, "rule_version": RULE_VERSION, "threshold": threshold, "evidence": evidence})
        if is_new:
            created.append(candidate)
    return created


@transaction.atomic
def resolve_candidate(user, candidate_id, action):
    get_user_model().objects.select_for_update().get(pk=user.pk)
    candidate = PreferenceCandidate.objects.select_for_update().get(pk=candidate_id, user=user)
    if candidate.status != "pending" or action not in {"accept", "reject"}:
        raise ValidationError("候選已處理或無效")
    current = CurrentPreference.objects.select_for_update().filter(user=user).select_related("preference").first()
    if action == "accept":
        if not current or current.preference_id != candidate.base_preference_id:
            candidate.status = "stale"
            candidate.resolved_at = timezone.now()
            candidate.save(update_fields=["status", "resolved_at"])
            return candidate
        generate_candidates(user)
        candidate.refresh_from_db()
        if candidate.status != "pending":
            return candidate
        for row in candidate.evidence:
            latest = FeedbackVersion.objects.filter(itinerary_id=row["itinerary_id"], itinerary__user=user).order_by("-version").first()
            if latest is None or latest.pk != row["id"] or not feedback_is_current(latest):
                candidate.status = "stale"
                candidate.resolved_at = timezone.now()
                candidate.save(update_fields=["status", "resolved_at"])
                return candidate
        if candidate.preference_key not in PREFERENCE_CHOICES or candidate.proposed_value not in dict(PREFERENCE_CHOICES[candidate.preference_key]):
            raise ValidationError("候選內容無效")
        values = {key: getattr(current.preference, key) for key in PREFERENCE_CHOICES}
        values[candidate.preference_key] = candidate.proposed_value
        candidate.applied_preference = save_current_preference(user, values, current.preference.version)
    candidate.status = "accepted" if action == "accept" else "rejected"
    candidate.resolved_at = timezone.now()
    candidate.save(update_fields=["status", "resolved_at", "applied_preference"])
    return candidate
