"""官方資料來源的有限重試及安全錯誤處理。"""

import json
import math
import os
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from datetime import date, datetime
from zoneinfo import ZoneInfo


class SourceError(Exception):
    """不含請求 URL、憑證或上游回應的來源錯誤。"""


def parse_moenv_records(payload: dict, required: set[str]) -> list[dict]:
    """保留官方原始欄位；欄位缺漏仍由上層判定品質。"""
    records = payload.get("records")
    if not isinstance(records, list):
        raise SourceError("資料來源缺少 records")
    result = []
    for record in records:
        if not isinstance(record, dict):
            raise SourceError("資料來源紀錄格式無效")
        normalized = {str(key).lower(): value for key, value in record.items()}
        if not required.issubset(normalized):
            raise SourceError("資料來源缺少必要欄位")
        result.append(normalized)
    return result


def optional_number(value: object) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise SourceError("資料來源數值無效")
    try:
        number = float(value)
    except ValueError:
        raise SourceError("資料來源數值無效") from None
    if not math.isfinite(number):
        raise SourceError("資料來源數值無效")
    return number


def parse_aqi(payload: dict) -> list[dict]:
    records = parse_moenv_records(payload, {"sitename", "siteid", "publishtime", "latitude", "longitude", "aqi"})
    for record in records:
        record["latitude"] = optional_number(record["latitude"])
        record["longitude"] = optional_number(record["longitude"])
        record["aqi"] = optional_number(record["aqi"])
        if record["aqi"] is not None and record["aqi"] < 0:
            raise SourceError("空品指標數值無效")
        record["published_at"] = parse_local_datetime(record["publishtime"])
    return records


def parse_local_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise SourceError("資料來源時間格式無效")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("/", "-"))
    except ValueError:
        raise SourceError("資料來源時間格式無效") from None
    return parsed.replace(tzinfo=ZoneInfo("Asia/Taipei")) if parsed.utcoffset() is None else parsed


def parse_forecast(payload: dict) -> list[dict]:
    records = parse_moenv_records(payload, {"area", "forecastdate", "timeperiod", "publishtime", "aqi", "majorpollutant"})
    for record in records:
        if not isinstance(record["area"], str) or not record["area"].strip() or not isinstance(record["timeperiod"], str) or not record["timeperiod"].strip():
            raise SourceError("空品預報區域或時段無效")
        try:
            record["forecast_date"] = date.fromisoformat(record["forecastdate"])
        except (TypeError, ValueError):
            raise SourceError("空品預報日期無效") from None
        record["published_at"] = parse_local_datetime(record["publishtime"])
        record["aqi"] = optional_number(record["aqi"])
        if record["aqi"] is not None and record["aqi"] < 0:
            raise SourceError("空品預報數值無效")
    return records


def parse_cwa_forecast(payload: dict) -> list[dict]:
    """保留官方逐點或區間原始時間，不推測點資料的有效區間。"""
    try:
        if "cwaopendata" in payload:
            root = payload["cwaopendata"]
            dataset = root["Dataset"]
            info = dataset["DatasetInfo"]
            published_at = parse_local_datetime(info["IssueTime"])
            updated_at = parse_local_datetime(info["Update"]) if info.get("Update") else None
            groups = [dataset["Locations"]]
        else:
            if str(payload["success"]).lower() != "true":
                raise ValueError
            groups = payload["records"]["Locations"]
            published_at = None
            updated_at = None
        if not isinstance(groups, list):
            raise ValueError
        result = []
        for group in groups:
            county = group["LocationsName"]
            for location in group["Location"]:
                for element in location["WeatherElement"]:
                    for item in element["Time"]:
                        element_value = item["ElementValue"]
                        if isinstance(element_value, dict):
                            item = {**item, "ElementValue": [element_value]}
                        elif not isinstance(element_value, list):
                            raise ValueError
                        if not ("DataTime" in item or ("StartTime" in item and "EndTime" in item)):
                            raise ValueError
                        if "DataTime" in item:
                            point_time = parse_local_datetime(item["DataTime"])
                            valid_from = valid_until = None
                        else:
                            point_time = None
                            valid_from = parse_local_datetime(item["StartTime"])
                            valid_until = parse_local_datetime(item["EndTime"])
                            if valid_until <= valid_from:
                                raise ValueError
                        result.append({"county": county, "township": location["LocationName"],
                                       "geocode": location.get("Geocode"),
                                       "latitude": optional_number(location.get("Latitude")),
                                       "longitude": optional_number(location.get("Longitude")),
                                       "published_at": published_at, "updated_at": updated_at,
                                       "point_time": point_time, "valid_from": valid_from, "valid_until": valid_until,
                                       "element": element["ElementName"], "time": item})
        return result
    except (AttributeError, KeyError, TypeError, ValueError):
        raise SourceError("氣象署回應結構無效") from None


DATASETS = {
    "moenv_aqi": ("https://data.moenv.gov.tw/api/v2/aqx_p_432", "query"),
    "moenv_forecast": ("https://data.moenv.gov.tw/api/v2/aqf_p_01", "query"),
}

CWA_COUNTIES = {
    "宜蘭縣": 1, "桃園市": 5, "新竹縣": 9, "苗栗縣": 13, "彰化縣": 17, "南投縣": 21,
    "雲林縣": 25, "嘉義縣": 29, "屏東縣": 33, "臺東縣": 37, "花蓮縣": 41, "澎湖縣": 45,
    "基隆市": 49, "新竹市": 53, "嘉義市": 57, "臺北市": 61, "高雄市": 65, "新北市": 69,
    "臺中市": 73, "臺南市": 77, "連江縣": 81, "金門縣": 85,
}
for _county, _code in CWA_COUNTIES.items():
    for _period, _offset in (("short", 0), ("week", 2)):
        DATASETS[f"cwa:{_county}:{_period}"] = (f"https://opendata.cwa.gov.tw/fileapi/v1/opendataapi/F-D0047-{_code + _offset:03d}", "cwa")


def request_limits() -> tuple[float, int]:
    try:
        timeout = float(os.environ.get("SOURCE_TIMEOUT_SECONDS", "10"))
        attempts = int(os.environ.get("SOURCE_MAX_ATTEMPTS", "2"))
    except ValueError:
        raise SourceError("資料來源請求設定無效") from None
    if not math.isfinite(timeout) or not 0 < timeout <= 30 or not 1 <= attempts <= 3:
        raise SourceError("資料來源請求設定超出範圍")
    return timeout, attempts


def fetch_configured_dataset(dataset: str) -> dict:
    """從環境取得憑證與請求限制，不保存或輸出憑證。"""
    if dataset not in DATASETS:
        raise SourceError("資料來源不存在")
    key_name = "CWA_API_KEY" if dataset.startswith("cwa:") else "MOENV_API_KEY"
    timeout, attempts = request_limits()
    return fetch_dataset(dataset, os.environ.get(key_name, ""), timeout=timeout, attempts=attempts)


def fetch_dataset(dataset: str, api_key: str, *, timeout: float = 10, attempts: int = 2, offset: int = 0, sort_by_publish_time: bool = False) -> dict:
    if dataset not in DATASETS or not api_key:
        raise SourceError("資料集或憑證未設定")
    if not 0 < timeout <= 30 or not 1 <= attempts <= 3 or offset < 0:
        raise ValueError("timeout 或重試次數超出允許範圍")
    base, auth_kind = DATASETS[dataset]
    headers = {"Accept": "application/json"}
    if auth_kind == "cwa":
        url = base + "?" + urlencode({"Authorization": api_key, "downloadType": "WEB", "format": "JSON"})
    else:
        params = {"api_key": api_key, "format": "json", "limit": "1000", "offset": str(offset)}
        if sort_by_publish_time:
            params["sort"] = "publishtime desc"
        url = base + "?" + urlencode(params)
    request = Request(url, headers=headers)
    for attempt in range(attempts):
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.load(response)
            # 環境部 v2 實測回傳頂層陣列，統一為解析器使用的 records 容器
            if dataset.startswith("moenv_") and isinstance(payload, list):
                payload = {"records": payload}
            if not isinstance(payload, dict):
                raise SourceError("資料來源格式無效")
            return payload
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504}:
                raise SourceError("資料來源拒絕請求") from None
        except (URLError, TimeoutError, socket.timeout):
            pass
        except (ValueError, UnicodeError):
            raise SourceError("資料來源格式無效") from None
        if attempt + 1 < attempts:
            time.sleep(min(2 ** attempt, 2))
    raise SourceError("資料來源暫時不可用") from None


def fetch_moenv_pages(dataset: str, api_key: str, *, max_pages: int = 20) -> dict:
    """使用官方 offset 分頁；達上限時回報不完整，絕不視為完整資料。"""
    if dataset not in {"moenv_aqi", "moenv_forecast"} or not 1 <= max_pages <= 100:
        raise ValueError("資料來源或分頁上限無效")
    records = []
    for page in range(max_pages):
        payload = fetch_dataset(dataset, api_key, offset=page * 1000)
        batch = payload.get("records")
        if not isinstance(batch, list):
            raise SourceError("資料來源回應缺少 records")
        records.extend(batch)
        if len(batch) < 1000:
            return {"records": records}
    raise SourceError("資料來源分頁達上限，結果不完整")


def fetch_latest_forecast(api_key: str, *, max_pages: int = 20, timeout: float = 10, attempts: int = 2) -> list[dict]:
    """依官方發布時間排序，僅取得第一個完整的預報發布批次。"""
    if not 1 <= max_pages <= 100:
        raise ValueError("分頁上限無效")
    latest = None
    previous = None
    result: list[dict] = []
    for page in range(max_pages):
        payload = fetch_dataset("moenv_forecast", api_key, offset=page * 1000, sort_by_publish_time=True, timeout=timeout, attempts=attempts)
        records = parse_forecast(payload)
        found_older = False
        for record in records:
            published = record["published_at"]
            if previous is not None and published > previous:
                raise SourceError("空品預報排序不符合預期")
            previous = published
            if latest is None:
                latest = published
            if published < latest:
                found_older = True
            else:
                result.append(record)
        if found_older:
            return result
        if len(records) < 1000:
            return result
    raise SourceError("空品預報分頁達上限，結果不完整")


def fetch_configured_latest_forecast() -> list[dict]:
    timeout, attempts = request_limits()
    return fetch_latest_forecast(os.environ.get("MOENV_API_KEY", ""), timeout=timeout, attempts=attempts)
