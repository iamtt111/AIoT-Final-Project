"""不可信模型輸出僅能成為待確認草稿。"""

import re
from datetime import timedelta

from django.utils import timezone

from .llm_client import LanguageServiceError, request_json

FIELDS = ("place_name", "county", "township", "start_time", "end_time", "activity_type", "outdoor_exposure")
PROMPT = "將使用者原文解析成 JSON 物件，包含 segments 陣列，每站欄位 place_name, county, township, start_time, end_time, activity_type, outdoor_exposure 均為字串；其他欄位只抄錄原文可直接找到的文字，不確定留空，不要猜測。時間可填原文 YYYY-MM-DDTHH:MM，或在 time_evidence 物件中以 start_time 與 end_time 指出包含相對日期和時間的原文片段，無法確定則留空。戶外暴露可填 outdoor、indoor、mixed 或原文中的戶外、室內、室內外。"


def _number(text: str) -> int:
    if text.isdigit():
        return int(text)
    digits = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if text == "十":
        return 10
    if "十" in text:
        left, right = text.split("十", 1)
        return (digits.get(left, 1) * 10) + digits.get(right, 0)
    return digits.get(text, -1)


def _relative_time(quote: object, original: str) -> str:
    if not isinstance(quote, str) or not quote or quote not in original:
        return ""
    days = {"今天": 0, "明天": 1, "後天": 2}
    found = [offset for word, offset in days.items() if word in quote]
    times = re.findall(r"(凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*([0-9一二兩三四五六七八九十]{1,3})\s*點\s*([0-9]{1,2}分|半)?", quote)
    if len(found) != 1 or len(times) != 1:
        return ""
    period, hour_text, minute_text = times[0]
    hour = _number(hour_text)
    minute = 30 if minute_text == "半" else int(minute_text[:-1]) if minute_text else 0
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return ""
    if period == "中午" and hour != 12:
        return ""
    if period in {"早上", "上午", "下午", "傍晚", "晚上", "凌晨"} and not 1 <= hour <= 12:
        return ""
    if period in {"傍晚", "晚上"} and hour == 12:
        return ""
    if period == "凌晨" and hour == 12:
        hour = 0
    elif period in {"下午", "傍晚", "晚上"} and 1 <= hour <= 11:
        hour += 12
    elif period == "中午" and hour == 12:
        pass
    elif not period and 1 <= hour <= 11:
        return ""
    elif period in {"上午", "早上"} and hour > 11:
        return ""
    date = timezone.localdate() + timedelta(days=found[0])
    return f"{date.isoformat()}T{hour:02d}:{minute:02d}"


def parse_draft(text: str, *, suggest_locations: bool = False) -> list[dict[str, str]]:
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > 8000:
        raise LanguageServiceError("請輸入不超過限制的行程描述")
    prompt = PROMPT
    if suggest_locations:
        prompt = prompt.replace("其他欄位只抄錄原文可直接找到的文字，不確定留空，不要猜測", "地點名稱與活動應依原文抄錄，不確定的時間與其他欄位留空")
        prompt += " 地點名稱可推測所屬台灣縣市與區鄉鎮，分別填入 county 與 township，無法判定留空；這些只是待使用者確認的建議。"
    result = request_json(prompt, {"text": text})
    rows = result.get("segments")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 20:
        raise LanguageServiceError("無法解析行程草稿，請修改描述後再試")
    parsed = []
    for row in rows:
        if not isinstance(row, dict) or any(key not in (*FIELDS, "time_evidence") for key in row):
            raise LanguageServiceError("行程草稿格式無效")
        evidence = row.get("time_evidence", result.get("time_evidence", {}) if len(rows) == 1 else {})
        if not isinstance(evidence, dict) or any(key not in {"start_time", "end_time"} for key in evidence):
            raise LanguageServiceError("行程草稿格式無效")
        item = {}
        for key in FIELDS:
            value = row.get(key, "")
            if not isinstance(value, str) or len(value) > 200:
                raise LanguageServiceError("行程草稿格式無效")
            value = value.strip()
            item[key] = value if value and (value in text or (suggest_locations and key in {"county", "township"})) else ""
        for field in ("start_time", "end_time"):
            if not item[field]:
                item[field] = _relative_time(evidence.get(field), text)
        if suggest_locations and len(rows) == 1 and not item["start_time"]:
            item["start_time"] = _relative_time(text, text)
        if item["outdoor_exposure"] not in {"", "outdoor", "indoor", "mixed"}:
            item["outdoor_exposure"] = {"戶外": "outdoor", "室內": "indoor", "室內外": "mixed"}.get(item["outdoor_exposure"], "")
        if item["outdoor_exposure"] not in {"", "outdoor", "indoor", "mixed"}:
            item["outdoor_exposure"] = ""
        parsed.append(item)
    return parsed
