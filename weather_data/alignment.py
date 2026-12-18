"""來源資料的保守時段匹配與快取有效性判斷。"""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class SourceInterval:
    source: str
    location: str
    data_kind: str
    valid_from: datetime
    valid_until: datetime
    published_at: datetime
    fetched_at: datetime


class SourceCache:
    """以來源、地點與原始有效區間隔離成功結果的程序內快取。"""

    def __init__(self):
        self._records: dict[tuple[str, str, str, datetime, datetime], tuple[SourceInterval, object]] = {}

    def put(self, record: SourceInterval, value: object) -> None:
        if value is None or record.data_kind not in {"observation", "forecast"}:
            return
        if any(t.utcoffset() is None for t in (record.valid_from, record.valid_until, record.published_at, record.fetched_at)):
            return
        if record.valid_from >= record.valid_until:
            return
        key = (record.source, record.location, record.data_kind, record.valid_from, record.valid_until)
        self._records[key] = (record, value)

    def get(self, *, source: str, location: str, data_kind: str, start: datetime, end: datetime, now: datetime, max_age: timedelta | None) -> object | None:
        entry = self.get_record(source=source, location=location, data_kind=data_kind, start=start, end=end, now=now, max_age=max_age)
        return entry[1] if entry is not None else None

    def get_record(self, *, source: str, location: str, data_kind: str, start: datetime, end: datetime, now: datetime, max_age: timedelta | None) -> tuple[SourceInterval, object] | None:
        candidates = ((record, value) for record, value in self._records.values()
                      if record.data_kind == data_kind and valid_cached(record, source=source, location=location, start=start, end=end, now=now, max_age=max_age))
        return max(candidates, key=lambda item: item[0].fetched_at, default=None)


def fully_covers(record: SourceInterval, *, source: str, location: str, start: datetime, end: datetime) -> bool:
    times = (record.valid_from, record.valid_until, start, end)
    if any(value.utcoffset() is None for value in times):
        return False
    return (record.source == source and record.location == location and start < end and record.valid_from <= start and end <= record.valid_until)


def valid_cached(record: SourceInterval, *, source: str, location: str, start: datetime, end: datetime, now: datetime, max_age: timedelta | None) -> bool:
    if max_age is None or max_age <= timedelta(0) or now.utcoffset() is None or record.published_at.utcoffset() is None or record.fetched_at.utcoffset() is None:
        return False
    if not fully_covers(record, source=source, location=location, start=start, end=end):
        return False
    if record.data_kind == "observation" and start > now:
        return False
    return (record.data_kind in {"forecast", "observation"} and timedelta(0) <= now - record.published_at <= max_age and record.published_at <= record.fetched_at <= now)
