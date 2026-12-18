"""固定合成資料的驗證與保存流程。"""

from datetime import datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.db import transaction

from .models import EnvironmentalSnapshot, Itinerary, ItinerarySegment, PreferenceVersion, SegmentDecision


def validated_save(instance):
    instance.full_clean()
    instance.save()
    return instance


@transaction.atomic
def process_sample():
    user, _ = get_user_model().objects.get_or_create(username="synthetic_example")
    itinerary = validated_save(Itinerary(user=user, name="合成範例"))
    start = datetime(2026, 10, 21, 1, tzinfo=timezone.utc)
    segment = validated_save(ItinerarySegment(itinerary=itinerary, place_name="臺中市南區", start_time=start, end_time=start + timedelta(hours=2), activity_type="walk", outdoor_exposure="outdoor"))
    preference, created = PreferenceVersion.objects.get_or_create(user=user, version=1, defaults={"rain_tolerance": "normal", "sun_protection_priority": "normal", "air_quality_sensitivity": "normal", "thermal_preference": "normal"})
    if created:
        preference.full_clean()
    snapshot = validated_save(EnvironmentalSnapshot(segment=segment, source_name="合成範例", source_type="example", data_kind="forecast", published_at=start, fetched_at=start, valid_from=start, valid_until=start + timedelta(hours=2), spatial_reference="township", values={"temperature": 25, "aqi": None}, quality={"rain": "missing", "uv": "missing", "air": "missing", "thermal": "available"}, synthetic=True))
    decision = validated_save(SegmentDecision(segment=segment, preference=preference, rule_id="synthetic-example", rule_version="example", evidence={"synthetic": True}, limitations=["合成資料，非正式規則判斷"]))
    decision.snapshots.add(snapshot)
    stored = SegmentDecision.objects.get(pk=decision.pk)
    stored_snapshot = stored.snapshots.get()
    return {"synthetic": stored_snapshot.synthetic, "segment_id": stored.segment_id, "values": stored_snapshot.values, "quality": stored_snapshot.quality, "evidence": stored.evidence, "limitations": stored.limitations}
