"""依訪客可見的來源資料生成輔助回答，無資料時不憑空推測。"""

import json
import re
from decimal import Decimal

from .llm_client import LanguageServiceError, request_json

PROMPT = ("你是繁體中文天氣助理。根據提供的行程、使用者本次偏好及官方資料回答，"
          "可給條件式生活準備建議；不可編造數值、時間、地點或天氣現象，"
          "不可把觀測當成未來預報或把過期資料說成最新，必須保留來源限制。"
          "資料不足時明說，不可推測。回傳 JSON：answer 是回答，references 是引用的資料 id 字串陣列。")


def answer_guest(results, preference, question, history):
    if not isinstance(question, str) or not question.strip() or len(question.encode("utf-8")) > 2000:
        raise LanguageServiceError("請輸入簡短的問題")
    evidence = []
    for index, row in enumerate(results):
        for value_index, item in enumerate(row.get("values", [])):
            evidence.append({"id": f"{index}:{value_index}", "stop": row.get("stop"), "data": item})
        if row.get("observation") and row["observation"].get("value") is not None:
            evidence.append({"id": f"{index}:observation", "stop": row.get("stop"), "data": row["observation"]})
    if not evidence:
        raise LanguageServiceError("目前沒有可供回答的預報資料")
    output = request_json(PROMPT, {"question": question, "preference": preference, "history": history[-4:], "evidence": evidence})
    answer = output.get("answer")
    refs = output.get("references")
    allowed = {item["id"] for item in evidence}
    if set(output) != {"answer", "references"} or not isinstance(answer, str) or not answer.strip() or len(answer) > 3000:
        raise LanguageServiceError("模型回應無法驗證，請參考原始資料")
    if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) for ref in refs) or len(refs) != len(set(refs)) or not set(refs).issubset(allowed):
        raise LanguageServiceError("模型回應來源無法驗證，請參考原始資料")
    sources = json.dumps([{key: item[key] for key in ("stop", "data")} for item in evidence if item["id"] in refs], ensure_ascii=False)
    supported_numbers = {Decimal(number) for number in re.findall(r"\d+(?:\.\d+)?", sources)}
    if any(Decimal(number) not in supported_numbers for number in re.findall(r"\d+(?:\.\d+)?", answer)):
        raise LanguageServiceError("模型回應含有無法核對的數值，請參考原始資料")
    return {"answer": answer.strip(), "references": refs}
