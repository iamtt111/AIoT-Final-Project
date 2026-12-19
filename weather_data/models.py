from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import m2m_changed
from django.dispatch import receiver
from django.utils import timezone


class Itinerary(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=200)


class SavedGuestExperience(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_guest_experiences")
    token = models.UUIDField(unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    payload = models.JSONField()
    feedback = models.TextField(blank=True)


class AdviceFeedback(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="advice_feedback")
    result_token = models.UUIDField()
    rating = models.CharField(max_length=20, choices=[("helpful", "很有幫助"), ("shorter", "希望精簡一些"),
                                                    ("clearer", "希望更清楚"), ("accuracy", "內容需要更準確")])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "result_token"], name="unique_user_advice_feedback")]


class ItinerarySegment(models.Model):
    itinerary = models.ForeignKey(Itinerary, on_delete=models.CASCADE, related_name="segments")
    place_name = models.CharField(max_length=200)
    county = models.CharField(max_length=50, null=True, blank=True)
    township = models.CharField(max_length=50, null=True, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    position_accuracy_m = models.FloatField(null=True, blank=True)
    is_current = models.BooleanField(default=True)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    activity_type = models.CharField(max_length=100)
    outdoor_exposure = models.CharField(max_length=100)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="segment_end_after_start")]

    def clean(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValidationError({"latitude": "緯度與經度必須同時提供", "longitude": "緯度與經度必須同時提供"})
        if isinstance(self.latitude, (int, float)) and not -90 <= self.latitude <= 90:
            raise ValidationError({"latitude": "緯度超出範圍"})
        if isinstance(self.longitude, (int, float)) and not -180 <= self.longitude <= 180:
            raise ValidationError({"longitude": "經度超出範圍"})
        for field in ("start_time", "end_time"):
            value = getattr(self, field)
            if hasattr(value, "utcoffset") and timezone.is_naive(value):
                raise ValidationError({field: "時間必須包含時區"})
        if hasattr(self.start_time, "utcoffset") and hasattr(self.end_time, "utcoffset") and timezone.is_aware(self.start_time) == timezone.is_aware(self.end_time) and self.end_time <= self.start_time:
            raise ValidationError({"end_time": "結束時間必須晚於開始時間"})


class PreferenceVersion(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    version = models.PositiveIntegerField()
    rain_tolerance = models.CharField(max_length=100)
    sun_protection_priority = models.CharField(max_length=100)
    air_quality_sensitivity = models.CharField(max_length=100)
    thermal_preference = models.CharField(max_length=100)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "version"], name="unique_user_preference_version")]


class CurrentPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="current_preference")
    preference = models.ForeignKey(PreferenceVersion, null=True, blank=True, on_delete=models.PROTECT)


class RawStationObservation(models.Model):
    segment = models.ForeignKey(ItinerarySegment, on_delete=models.CASCADE, related_name="raw_observations")
    station_id = models.CharField(max_length=40)
    station_name = models.CharField(max_length=100)
    aqi = models.FloatField(null=True)
    published_at = models.DateTimeField()
    fetched_at = models.DateTimeField()
    distance_km = models.FloatField()
    reference_type = models.CharField(max_length=30)
    reference_source = models.CharField(max_length=200)


class EnvironmentalSnapshot(models.Model):
    segment = models.ForeignKey(ItinerarySegment, on_delete=models.CASCADE, related_name="snapshots")
    source_name = models.CharField(max_length=200)
    source_type = models.CharField(max_length=100)
    data_kind = models.CharField(max_length=20, choices=[("observation", "observation"), ("forecast", "forecast")])
    published_at = models.DateTimeField()
    fetched_at = models.DateTimeField()
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    spatial_reference = models.CharField(max_length=200)
    reference_type = models.CharField(max_length=30, null=True, blank=True)
    reference_source = models.CharField(max_length=200, null=True, blank=True)
    station_name = models.CharField(max_length=100, null=True, blank=True)
    station_id = models.CharField(max_length=40, null=True, blank=True)
    station_distance_km = models.FloatField(null=True, blank=True)
    major_pollutant = models.CharField(max_length=100, null=True, blank=True)
    limitations = models.JSONField(default=list, blank=True)
    values = models.JSONField(default=dict)
    quality = models.JSONField(default=dict)
    synthetic = models.BooleanField(default=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(valid_until__gt=F("valid_from")), name="snapshot_end_after_start")]

    def clean(self):
        errors = {}
        if isinstance(self.station_distance_km, (int, float)) and self.station_distance_km < 0:
            errors["station_distance_km"] = "距離不可為負數"
        for field in ("published_at", "fetched_at", "valid_from", "valid_until"):
            value = getattr(self, field)
            if hasattr(value, "utcoffset") and timezone.is_naive(value):
                errors[field] = "時間必須包含時區"
        if hasattr(self.valid_from, "utcoffset") and hasattr(self.valid_until, "utcoffset") and timezone.is_aware(self.valid_from) == timezone.is_aware(self.valid_until) and self.valid_until <= self.valid_from:
            errors["valid_until"] = "結束時間必須晚於開始時間"
        aspects = {"rain", "uv", "air", "thermal"}
        allowed = {"available", "missing", "stale", "spatially-coarse", "unavailable"}
        if not isinstance(self.quality, dict) or set(self.quality) != aspects or any(not isinstance(value, str) or value not in allowed for value in self.quality.values()):
            errors["quality"] = "必須為四個面向指定有效品質狀態"
        if not isinstance(self.values, dict):
            errors["values"] = "資料值必須是物件"
        else:
            for key, value in self.values.items():
                if key not in {"temperature", "humidity", "precipitation_probability", "uv_index", "aqi"} or (value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)))):
                    errors["values"] = "資料值必須使用已知欄位及數值或 null"
                    break
        if errors:
            raise ValidationError(errors)


class SegmentDecision(models.Model):
    segment = models.ForeignKey(ItinerarySegment, on_delete=models.CASCADE, related_name="decisions")
    preference = models.ForeignKey(PreferenceVersion, on_delete=models.PROTECT)
    snapshots = models.ManyToManyField(EnvironmentalSnapshot, related_name="decisions")
    rule_id = models.CharField(max_length=100)
    rule_version = models.CharField(max_length=100)
    evidence = models.JSONField(default=dict)
    limitations = models.JSONField(default=list, blank=True)

    def clean(self):
        if self.segment_id and self.preference_id and self.segment.itinerary.user_id != self.preference.user_id:
            raise ValidationError({"preference": "偏好與行程必須屬於同一使用者"})


class FeedbackVersion(models.Model):
    itinerary = models.ForeignKey(Itinerary, on_delete=models.CASCADE, related_name="feedback_versions")
    version = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)
    weather_match = models.CharField(max_length=20)
    usefulness = models.CharField(max_length=20)
    comment = models.TextField(blank=True)
    directions = models.JSONField(default=dict)
    segment_evidence = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["itinerary", "version"], name="unique_itinerary_feedback_version")]


class PreferenceCandidate(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preference_candidates")
    base_preference = models.ForeignKey(PreferenceVersion, on_delete=models.PROTECT, related_name="candidates")
    preference_key = models.CharField(max_length=40)
    proposed_value = models.CharField(max_length=100)
    rule_version = models.CharField(max_length=20)
    threshold = models.PositiveIntegerField()
    evidence = models.JSONField(default=list)
    evidence_key = models.TextField()
    status = models.CharField(max_length=20, default="pending")
    created_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    applied_preference = models.ForeignKey(PreferenceVersion, null=True, blank=True, on_delete=models.PROTECT, related_name="applied_candidates")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "preference_key", "proposed_value", "evidence_key"], name="unique_candidate_evidence")]


@receiver(m2m_changed, sender=SegmentDecision.snapshots.through)
def validate_snapshot_segments(sender, instance, action, reverse, pk_set, **kwargs):
    if action != "pre_add" or not pk_set:
        return
    if reverse:
        invalid = SegmentDecision.objects.filter(pk__in=pk_set).exclude(segment_id=instance.segment_id).exists()
    else:
        invalid = EnvironmentalSnapshot.objects.filter(pk__in=pk_set).exclude(segment_id=instance.segment_id).exists()
    if invalid:
        raise ValidationError("決策與環境快照必須屬於同一行程段")
