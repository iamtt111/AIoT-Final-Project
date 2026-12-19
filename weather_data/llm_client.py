"""Groq JSON 介面；錯誤不包含憑證、請求或供應商回應。"""

import json
import os
import groq

MAX_INPUT_BYTES = 12000
MAX_RESPONSE_BYTES = 65536
MODEL_DEFAULT = "openai/gpt-oss-20b"


class LanguageServiceError(Exception):
    pass


def request_json(system: str, payload: dict) -> dict:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    model = os.environ.get("GROQ_MODEL", MODEL_DEFAULT).strip()
    if not api_key or not model or len(model) > 150:
        raise LanguageServiceError("語言服務未設定")
    try:
        timeout = float(os.environ.get("GROQ_TIMEOUT_SECONDS", "15"))
        if not 0 < timeout <= 60:
            raise ValueError
    except ValueError:
        raise LanguageServiceError("語言服務設定無效") from None
    user_content = json.dumps(payload, ensure_ascii=False)
    if len(system.encode("utf-8")) + len(user_content.encode("utf-8")) > MAX_INPUT_BYTES:
        raise LanguageServiceError("輸入過長")
    try:
        with groq.Groq(api_key=api_key, timeout=timeout, max_retries=0) as client:
            with client.chat.completions.with_streaming_response.create(
                model=model, messages=[{"role": "system", "content": system}, {"role": "user", "content": user_content}],
                response_format={"type": "json_object"}, temperature=0, max_completion_tokens=2048,
            ) as response:
                raw = bytearray()
                for chunk in response.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise LanguageServiceError("語言服務回應過長")
        result = json.loads(raw)["choices"][0]["message"]["content"]
        decoded = json.loads(result)
        if not isinstance(decoded, dict):
            raise ValueError
        return decoded
    except groq.APIStatusError as error:
        if error.status_code == 429:
            raise LanguageServiceError("語言服務額度不足或請求過於頻繁") from None
        if error.status_code == 401:
            raise LanguageServiceError("語言服務驗證失敗，請檢查 API 金鑰設定") from None
        if error.status_code == 403:
            raise LanguageServiceError("語言服務請求遭拒絕（HTTP 403），請檢查模型權限及網路設定") from None
        raise LanguageServiceError("語言服務暫時不可用") from None
    except (groq.APIError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError, UnicodeError):
        raise LanguageServiceError("語言服務暫時不可用或回應格式無效") from None
