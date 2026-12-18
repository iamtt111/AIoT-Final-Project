"""獨立取得各來源，保留部分成功結果及不可用原因。"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .alignment import SourceCache, SourceInterval, valid_cached
from .official_sources import SourceError


@dataclass(frozen=True)
class SourceResult:
    source: str
    available: bool
    records: object | None
    limitation: str | None


def collect_sources(sources: dict[str, Callable[[], object]]) -> dict[str, SourceResult]:
    results = {}
    for name, fetch in sources.items():
        try:
            records = fetch()
            if records is None:
                raise SourceError("來源未提供資料")
            results[name] = SourceResult(name, True, records, None)
        except SourceError:
            results[name] = SourceResult(name, False, None, "來源資料不可用")
    return results


def fetch_with_cache(fetch: Callable[[], tuple[SourceInterval, object]], cache: SourceCache, *,
                     source: str, location: str, data_kind: str, start: datetime, end: datetime,
                     now: datetime, max_age: timedelta | None) -> tuple[SourceInterval, object, bool] | None:
    """回傳原始來源時間及是否使用快取；未知有效性不回退。"""
    try:
        record, value = fetch()
        if (value is None or record.data_kind != data_kind or
                not valid_cached(record, source=source, location=location, start=start, end=end, now=now, max_age=max_age)):
            raise SourceError("來源結果不符合條件")
        cache.put(record, value)
        return record, value, False
    except SourceError:
        entry = cache.get_record(source=source, location=location, data_kind=data_kind, start=start, end=end, now=now, max_age=max_age)
        return (entry[0], entry[1], True) if entry is not None else None
