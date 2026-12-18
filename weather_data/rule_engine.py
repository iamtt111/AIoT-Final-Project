"""階段 3 有據可查、可重現的純規則運算。"""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Rule:
    rule_id: str
    version: str
    aspect: str
    field: str
    source: str
    checked_on: str
    unit: str
    boundaries: tuple[int, ...]


RULES = {
    ("uv-protection", "1"): Rule("uv-protection", "1", "uv", "uv_index", "https://www.who.int/news/item/21-06-2022-sunsmart-global-uv-app-helps-protect-you-from-the-dangers-of-the-sun-and-promotes-public-health", "2026-12-18", "index", (3,)),
    ("aqi-category", "1"): Rule("aqi-category", "1", "air", "aqi", "https://airtw.moenv.gov.tw/cht/Information/Standard/AirQualityIndicatorNew.aspx", "2026-12-18", "AQI", (50, 100, 150, 200, 300, 500)),
}


class UnknownRule(ValueError):
    pass


def get_rule(rule_id: str, version: str) -> Rule:
    try:
        return RULES[(rule_id, version)]
    except KeyError:
        raise UnknownRule("規則版本不可用") from None


def evaluate(rule_id: str, version: str, value: object, *, pollutant: str | None = None) -> dict:
    rule = get_rule(rule_id, version)
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not isfinite(value) or value < 0:
        return {"status": "unavailable", "reason": "資料值無效", "aspect": rule.aspect}
    if rule.aspect == "uv":
        return {"status": "available", "aspect": "uv", "value": value,
                "code": "uv-protection" if value >= rule.boundaries[0] else "uv-below-protection-threshold",
                "priority": "protection" if value >= rule.boundaries[0] else "information"}
    if value > rule.boundaries[-1] or int(value) != value:
        return {"status": "unavailable", "reason": "AQI 超出已確認的整數分級", "aspect": "air"}
    limits = zip(rule.boundaries, ("good", "moderate", "sensitive", "unhealthy", "very-unhealthy", "hazardous"))
    category = next(label for limit, label in limits if value <= limit)
    return {"status": "available", "aspect": "air", "value": value, "code": category,
            "pollutant": pollutant or None, "priority": "protection" if value > rule.boundaries[1] else "information"}


def unsupported(aspect: str) -> dict:
    if aspect not in {"rain", "thermal"}:
        raise ValueError("未知或已支援的面向")
    return {"status": "unavailable", "aspect": aspect, "reason": "適用規則依據尚未確認"}
