"""評估報告的計數與分母處理，不依賴外部模型服務。"""

from math import isfinite


def proportion(numerator: int, denominator: int) -> dict:
    """保留計數；沒有適用項目時不產生誤導性的零比例。"""
    if numerator < 0 or denominator < 0 or numerator > denominator:
        raise ValueError("比例計數無效")
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def _labels(record: dict, key: str) -> set[str]:
    values = record[key]
    if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
        raise ValueError(f"{key} 必須是非空文字組成的清單")
    return set(values)


def subjective_ratings(ratings: list[int]) -> dict:
    """彙整 1–5 分主觀評分；空清單代表尚未執行。"""
    if any(isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5 for value in ratings):
        raise ValueError("主觀評分必須是 1 至 5 的整數")
    return {"sample_size": len(ratings), "mean": sum(ratings) / len(ratings) if ratings else None}


def summarize(records: list[dict]) -> dict:
    """僅評分成功輸出；失敗另列，避免把缺少輸出當成正確答案。"""
    if not records:
        return {"omission_rate": proportion(0, 0), "disclosure_rate": proportion(0, 0),
                "failure_rate": proportion(0, 0), "mean_response_ms": None, "timed_count": 0}
    omitted = reminders = disclosed = limitations = failures = 0
    durations = []
    for record in records:
        success = record["success"]
        if not isinstance(success, bool):
            raise ValueError("success 必須是布林值")
        elapsed = record.get("elapsed_ms")
        if elapsed is not None:
            if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or not isfinite(elapsed) or elapsed < 0:
                raise ValueError("回應時間必須為非負有限數值")
            durations.append(elapsed)
        if not success:
            failures += 1
            continue
        required = _labels(record, "required_reminders")
        shown = _labels(record, "shown_reminders")
        expected_limits = _labels(record, "required_limitations")
        shown_limits = _labels(record, "shown_limitations")
        reminders += len(required)
        omitted += len(required - shown)
        limitations += len(expected_limits)
        disclosed += len(expected_limits & shown_limits)
    return {"omission_rate": proportion(omitted, reminders),
            "disclosure_rate": proportion(disclosed, limitations),
            "failure_rate": proportion(failures, len(records)),
            "mean_response_ms": sum(durations) / len(durations) if durations else None,
            "timed_count": len(durations)}
