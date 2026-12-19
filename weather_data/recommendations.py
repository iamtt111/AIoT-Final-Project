"""以固定文字呈現和彙整已保存的結構化決策。"""

from copy import deepcopy

from .models import SegmentDecision


TEMPLATES = {
    "uv-protection": "紫外線指數達到防曬建議範圍，請採取防曬措施",
    "uv-below-protection-threshold": "紫外線指數低於此規則的防曬建議門檻",
    "good": "空氣品質指標為良好等級",
    "moderate": "空氣品質指標為普通等級",
    "sensitive": "空品對敏感族群不健康；敏感族群宜減少戶外及體力消耗活動，必要外出時配戴口罩",
    "unhealthy": "空品對所有族群不健康；敏感族群宜留在室內並減少體力消耗，一般民眾有不適時應減少戶外活動",
    "very-unhealthy": "空品非常不健康；一般民眾應減少戶外活動，敏感族群宜留在室內",
    "hazardous": "空品達危害等級；應避免戶外活動，必要外出時使用口罩等防護用具",
}


def preference_note(evidence: dict) -> str | None:
    version = evidence.get("template_version")
    result = evidence.get("result", {})
    if version not in {"2", "3"} or result.get("status") != "available":
        return None
    preferences = evidence.get("subject", {}).get("preference_values", {})
    if result.get("code") == "uv-protection":
        value = preferences.get("sun_protection_priority")
        if value == "high":
            return "可提前準備遮陽及防曬用品"
        if version == "3":
            return {"sunscreen": "可依個人偏好準備防曬乳", "shade": "可依個人偏好準備帽子或遮陽傘", "combined": "可依個人偏好準備多種防曬用品"}.get(value)
    if result.get("aspect") == "air":
        value = preferences.get("air_quality_sensitivity")
        if value == "sensitive":
            return "可留意身體狀況並參考官方空品活動建議"
        if version == "3":
            return {"mask": "可依個人偏好預先準備口罩", "indoor": "可依個人偏好留意室內活動選擇"}.get(value)
    return None


def present(decisions: list[SegmentDecision]) -> dict:
    groups: dict[tuple, dict] = {}
    unavailable = []
    for decision in decisions:
        evidence = decision.evidence
        if evidence.get("template_version") not in {"1", "2", "3"}:
            raise ValueError("歷史模板版本不可用")
        result = evidence["result"]
        item = {"segment": deepcopy(evidence["subject"]), "rule": deepcopy(evidence["rule"]),
                "snapshot": deepcopy(evidence["snapshot"]), "limitations": deepcopy(evidence["limitations"]),
                "result": deepcopy(result)}
        item["preference_note"] = preference_note(evidence)
        if result["status"] != "available":
            unavailable.append(item)
            continue
        code = result["code"]
        if code not in TEMPLATES:
            raise ValueError("歷史文字模板不可用")
        # 限制不同的提醒不合併，避免隱藏任一站點的限制
        key = (result["aspect"], code, result["priority"], tuple(evidence["limitations"]))
        if key not in groups:
            groups[key] = {"text": TEMPLATES[code], "priority": result["priority"], "items": []}
        groups[key]["items"].append(item)
    reminders = sorted(groups.values(), key=lambda item: (0 if item["priority"] == "protection" else 1, item["text"]))
    for reminder in reminders:
        reminder["items"].sort(key=lambda item: (item["segment"]["start_time"], item["segment"]["segment_id"]))
    unavailable.sort(key=lambda item: (item["segment"]["start_time"], item["rule"]["id"]))
    return {"reminders": reminders, "unavailable": unavailable}
