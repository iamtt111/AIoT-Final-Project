"""產生並保存具版本化輸入證據的分站決策。"""

from copy import deepcopy
from datetime import datetime

from django.db import transaction
from django.core.exceptions import ValidationError

from .decision_inputs import InputPolicy, choose_snapshot, validate_ownership
from .models import EnvironmentalSnapshot, ItinerarySegment, PreferenceVersion, SegmentDecision
from .rule_engine import evaluate, get_rule, unsupported


def snapshot_evidence(snapshot: EnvironmentalSnapshot) -> dict:
    return {"id": snapshot.pk, "source_name": snapshot.source_name, "source_type": snapshot.source_type,
            "data_kind": snapshot.data_kind, "published_at": snapshot.published_at.isoformat(),
            "fetched_at": snapshot.fetched_at.isoformat(), "valid_from": snapshot.valid_from.isoformat(),
            "valid_until": snapshot.valid_until.isoformat(), "spatial_reference": snapshot.spatial_reference,
            "reference_type": snapshot.reference_type, "reference_source": snapshot.reference_source,
            "station_id": snapshot.station_id, "station_name": snapshot.station_name,
            "station_distance_km": snapshot.station_distance_km, "major_pollutant": snapshot.major_pollutant,
            "values": deepcopy(snapshot.values), "quality": deepcopy(snapshot.quality),
            "limitations": deepcopy(snapshot.limitations), "synthetic": snapshot.synthetic}


@transaction.atomic
def decide_segment(segment: ItinerarySegment, preference: PreferenceVersion, snapshots: list[EnvironmentalSnapshot], *, at: datetime, policy: InputPolicy) -> list[SegmentDecision]:
    if at.utcoffset() is None:
        raise ValidationError("判斷時間必須包含時區")
    validate_ownership(segment, preference, snapshots)
    decisions = []
    preference_values = {key: getattr(preference, key) for key in ("rain_tolerance", "sun_protection_priority", "air_quality_sensitivity", "thermal_preference")}
    subject = {"segment_id": segment.pk, "place_name": segment.place_name, "start_time": segment.start_time.isoformat(),
               "end_time": segment.end_time.isoformat(), "activity_type": segment.activity_type,
               "outdoor_exposure": segment.outdoor_exposure, "preference_version": preference.version,
               "preference_id": preference.pk, "preference_values": preference_values}
    for aspect, rule_id in (("rain", "rain-unconfirmed"), ("uv", "uv-protection"), ("air", "aqi-category"), ("thermal", "thermal-unconfirmed")):
        selected = None
        if aspect in {"rain", "thermal"}:
            result = unsupported(aspect)
            source = None
            rule_metadata = None
        else:
            rule = get_rule(rule_id, "1")
            source = rule.source
            rule_metadata = {"checked_on": rule.checked_on, "unit": rule.unit, "boundaries": list(rule.boundaries)}
            selected, reason = choose_snapshot(segment, snapshots, rule, at=at, policy=policy)
            result = ({"status": "unavailable", "aspect": aspect, "reason": reason} if selected is None else
                      evaluate(rule_id, "1", selected.values[rule.field], pollutant=selected.major_pollutant))
        limitations = deepcopy(selected.limitations) if selected is not None else [result.get("reason", "資料不可用")]
        if selected is not None and selected.synthetic:
            limitations.append("使用合成測試資料，非真實官方資料")
        evidence = {"schema_version": 1, "template_version": "3", "subject": deepcopy(subject), "rule": {"id": rule_id, "version": "1", "source": source, "metadata": rule_metadata},
                    "evaluated_at": at.isoformat(), "policy": {"max_age_seconds": policy.max_age.total_seconds() if policy.max_age else None,
                    "max_age_by_source_seconds": {key: value.total_seconds() for key, value in (policy.max_age_by_source or {}).items()},
                    "allow_spatially_coarse": policy.allow_spatially_coarse, "air_region": policy.air_region,
                    "max_station_distance_km": policy.max_station_distance_km}, "snapshot": snapshot_evidence(selected) if selected else None,
                    "result": deepcopy(result), "limitations": deepcopy(limitations)}
        decision = SegmentDecision(segment=segment, preference=preference, rule_id=rule_id, rule_version="1", evidence=evidence, limitations=limitations)
        decision.full_clean()
        decision.save()
        if selected:
            decision.snapshots.add(selected)
        decisions.append(decision)
    return decisions


def replay(decision: SegmentDecision) -> dict:
    evidence = decision.evidence
    rule = evidence.get("rule", {})
    rule_id, version = rule.get("id"), rule.get("version")
    if rule_id in {"rain-unconfirmed", "thermal-unconfirmed"}:
        if version != "1":
            raise ValueError("歷史規則版本不可用")
        return unsupported("rain" if rule_id == "rain-unconfirmed" else "thermal")
    configured = get_rule(rule_id, version)
    snapshot = evidence.get("snapshot")
    if snapshot is None:
        return deepcopy(evidence["result"])
    return evaluate(rule_id, version, snapshot["values"].get(configured.field), pollutant=snapshot.get("major_pollutant"))
