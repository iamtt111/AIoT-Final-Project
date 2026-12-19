"""規則輸入的身分、時空、品質與資料選擇。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from django.core.exceptions import ValidationError

from .models import EnvironmentalSnapshot, ItinerarySegment, PreferenceVersion
from .rule_engine import Rule


@dataclass(frozen=True)
class InputPolicy:
    max_age: timedelta | None
    allow_spatially_coarse: bool = False
    air_region: str | None = None
    max_station_distance_km: float | None = None
    max_age_by_source: dict[str, timedelta] | None = None


def validate_ownership(segment: ItinerarySegment, preference: PreferenceVersion, snapshots: list[EnvironmentalSnapshot]) -> None:
    segment.full_clean()
    preference.full_clean()
    if segment.pk is None or preference.pk is None or preference.user_id != segment.itinerary.user_id:
        raise ValidationError("行程與偏好必須屬於同一使用者並已保存")
    for snapshot in snapshots:
        snapshot.full_clean()
        if snapshot.pk is None or snapshot.segment_id != segment.pk:
            raise ValidationError("快照必須已保存且屬於同一行程段")
        if not isinstance(snapshot.limitations, list) or any(not isinstance(item, str) for item in snapshot.limitations):
            raise ValidationError("快照限制必須是文字清單")


def choose_snapshot(segment: ItinerarySegment, snapshots: list[EnvironmentalSnapshot], rule: Rule, *, at: datetime, policy: InputPolicy) -> tuple[EnvironmentalSnapshot | None, str | None]:
    if at.utcoffset() is None or (policy.max_age is None and not policy.max_age_by_source):
        return None, "新鮮度條件或判斷時間未知"
    candidates = []
    for snapshot in snapshots:
        max_age = (policy.max_age_by_source or {}).get(snapshot.source_type, policy.max_age)
        if max_age is None or max_age <= timedelta(0):
            continue
        if rule.aspect == "uv" and (snapshot.source_name != "中央氣象署" or not snapshot.source_type.startswith("cwa:")):
            continue
        if rule.aspect == "uv" and (not segment.county or not segment.township or snapshot.spatial_reference != f"{segment.county}{segment.township}" or snapshot.source_type not in {f"cwa:{segment.county}:short", f"cwa:{segment.county}:week"}):
            continue
        if rule.aspect == "air" and (snapshot.source_name != "環境部" or snapshot.source_type not in {"aqx_p_432", "aqf_p_01"}):
            continue
        if rule.aspect == "air" and ((snapshot.source_type == "aqx_p_432") != (snapshot.data_kind == "observation")):
            continue
        if rule.aspect == "air" and snapshot.data_kind == "forecast" and (not policy.air_region or snapshot.spatial_reference != policy.air_region):
            continue
        if rule.aspect == "air" and snapshot.data_kind == "observation" and (not snapshot.station_id or not snapshot.station_name or snapshot.spatial_reference != snapshot.station_name):
            continue
        if rule.aspect == "air" and snapshot.data_kind == "observation":
            distance, limit = snapshot.station_distance_km, policy.max_station_distance_km
            if (distance is None or limit is None or not isfinite(distance) or not isfinite(limit)
                    or distance < 0 or limit <= 0 or distance > limit):
                continue
        value = snapshot.values.get(rule.field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
            continue
        if snapshot.quality.get(rule.aspect) not in ({"available", "spatially-coarse"} if policy.allow_spatially_coarse else {"available"}):
            continue
        if any(t.utcoffset() is None for t in (snapshot.valid_from, snapshot.valid_until, snapshot.published_at, snapshot.fetched_at)):
            continue
        if not (snapshot.valid_from <= segment.start_time < segment.end_time <= snapshot.valid_until):
            continue
        if not (timedelta(0) <= at - snapshot.published_at <= max_age and snapshot.published_at <= snapshot.fetched_at <= at):
            continue
        if snapshot.data_kind == "observation" and segment.start_time > at:
            continue
        if snapshot.data_kind not in {"forecast", "observation"}:
            continue
        candidates.append(snapshot)
    if not candidates:
        return None, "資料缺漏、時空不符、過期或代表性未確認"
    newest = max(snapshot.published_at for snapshot in candidates)
    best = [snapshot for snapshot in candidates if snapshot.published_at == newest]
    if len(best) != 1:
        return None, "多筆同時發布的資料無法消除歧義"
    return best[0], None
