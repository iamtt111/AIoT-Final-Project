"""依已保存決策產生輔助說明，原始證據仍是判斷來源。"""

import json
import re
from .llm_client import LanguageServiceError, request_json

PROMPT = "你是繁體中文個人化天氣主播。只能依 decisions 已保存資料回答，優先提醒重要防護與資料限制，不能把不可判斷寫成安全，不得編造數字、時段或建議。對與資料無關的問題說明無法根據提供資料回答。只輸出 JSON 物件：narrative 為簡短自然語句，decision_ids 為引用的整數編號陣列。當 mode 為 summary 時必須列出 decisions 每一筆 id，包括不可判斷的項目；當 mode 為 question 時選取相關決策。"


def explain_decisions(decisions, question: str, *, summary: bool = False, history=None):
    if not question.strip() or len(question.encode("utf-8")) > 2000:
        raise LanguageServiceError("請輸入問題，並避免過長")
    candidates = list(decisions)
    if not candidates:
        raise LanguageServiceError("目前沒有可用的相關決策證據")
    payload = {"mode": "summary" if summary else "question", "question": question, "history": (history or [])[-4:], "decisions": [{"id": d.pk, "subject": d.evidence.get("subject", {}), "result": d.evidence.get("result", {}), "snapshot": d.evidence.get("snapshot"), "limitations": d.evidence.get("limitations", [])} for d in candidates]}
    output = request_json(PROMPT, payload)
    ids = output.get("decision_ids")
    allowed = {d.pk for d in candidates}
    narrative = output.get("narrative")
    if set(output) != {"decision_ids", "narrative"} or not isinstance(narrative, str) or not narrative.strip() or len(narrative) > 3000 or not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids) or len(ids) != len(set(ids)) or not set(ids).issubset(allowed) or (summary and set(ids) != allowed):
        raise LanguageServiceError("模型回應無法驗證，請參考原始建議")
    sources = json.dumps([decision.evidence for decision in candidates if decision.pk in ids], ensure_ascii=False)
    if any(number not in sources for number in re.findall(r"\d+(?:\.\d+)?", narrative)):
        raise LanguageServiceError("模型回應含有無法核對的數值，請參考原始建議")
    return {"narrative": narrative.strip(), "references": ids}
