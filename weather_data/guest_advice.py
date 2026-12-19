"""依訪客可見的來源資料生成輔助回答，無資料時不憑空推測。"""

import json
import re
from decimal import Decimal

from .llm_client import LanguageServiceError, request_json

PROMPT = ("你是繁體中文天氣助理。根據提供的行程、使用者本次偏好及官方資料回答，"
          "可給條件式生活準備建議；不可編造數值、時間、地點或天氣現象，"
          "不可把觀測當成未來預報或把過期資料說成最新，必須保留來源限制。"
          "資料不足時明說，不可推測。answer 請用短段落、Markdown 粗體與項目符號整理，避免編號清單。"
          "evidence 的 id 冒號前是 stops 陣列索引，source_index 對應 sources 陣列索引。"
          "回傳 JSON：answer 是回答，references 是引用的資料 id 字串陣列。")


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
    stops = [{key: row.get("stop", {}).get(key) for key in ("place_name", "county", "township", "start_time", "end_time")}
             for row in results]
    compact = []
    sources: list[dict] = []
    source_ids = {}
    for item in evidence:
        data = item["data"]
        source_key = (data.get("data_kind"), data.get("source"), data.get("location"), data.get("published_at"), tuple(data.get("limitations") or []))
        if source_key not in source_ids:
            source_ids[source_key] = len(sources)
            sources.append({"kind": source_key[0], "source": source_key[1], "location": source_key[2],
                            "published": source_key[3], "limits": list(source_key[4])})
        compact.append({"id": item["id"], "metric": data.get("key"), "value": data.get("value"),
                        "source_index": source_ids[source_key], "from": data.get("valid_from"), "to": data.get("valid_until")})
    output = request_json(PROMPT, {"question": question, "preference": preference, "history": history[-4:], "stops": stops, "sources": sources, "evidence": compact})
    answer = output.get("answer")
    refs = output.get("references")
    allowed = {item["id"] for item in evidence}
    if set(output) != {"answer", "references"} or not isinstance(answer, str) or not answer.strip() or len(answer) > 3000:
        raise LanguageServiceError("模型回應無法驗證，請參考原始資料")
    if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) for ref in refs) or len(refs) != len(set(refs)) or not set(refs).issubset(allowed):
        raise LanguageServiceError("模型回應來源無法驗證，請參考原始資料")
    source_text = json.dumps({"stops": stops, "cited": [item["data"] for item in evidence if item["id"] in refs]}, ensure_ascii=False)
    supported_numbers = {Decimal(number) for number in re.findall(r"\d+(?:\.\d+)?", source_text)}
    narrative = re.sub(r"(?m)^\s*\d+[.)、]\s*", "", answer)
    if any(Decimal(number) not in supported_numbers for number in re.findall(r"\d+(?:\.\d+)?", narrative)):
        raise LanguageServiceError("模型回應含有無法核對的數值，請參考原始資料")
    return {"answer": answer.strip(), "references": refs}
