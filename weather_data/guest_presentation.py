"""將預報裁切至行程並按指標分組；不改寫原始來源。"""

from datetime import datetime

from django.utils import timezone


def _parse(value):
    try:
        result = datetime.fromisoformat(value)
        return result if result.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def _reading_time(item: dict) -> datetime:
    return item["sort"]


def group_guest_results(results):
    output = []
    for row in results or []:
        stop = row.get("stop") or {}
        start, end = _parse(stop.get("start_time")), _parse(stop.get("end_time"))
        groups: dict[str, list[dict]] = {}
        sources = []
        seen_sources = set()
        chosen: dict[tuple, tuple[tuple, dict]] = {}
        for item in row.get("values", []):
            valid_from, valid_until = _parse(item.get("valid_from")), _parse(item.get("valid_until"))
            if not all((start, end, valid_from, valid_until)):
                continue
            clip_from, clip_until = max(start, valid_from), min(end, valid_until)
            if clip_from >= clip_until:
                continue
            key = item.get("key")
            signature = (key, clip_from, clip_until)
            published = _parse(item.get("published_at"))
            rank = (-(valid_until - valid_from).total_seconds(), published.timestamp() if published else 0)
            if signature not in chosen or rank > chosen[signature][0]:
                chosen[signature] = (rank, item)
            source_signature = (item.get("source"), item.get("location"), item.get("published_at"), tuple(item.get("limitations") or []))
            if source_signature not in seen_sources:
                sources.append(item)
                seen_sources.add(source_signature)
        for (key, clip_from, clip_until), (_, item) in chosen.items():
            groups.setdefault(key, []).append({"value": item.get("value"),
                "start": timezone.localtime(clip_from).strftime("%m/%d %H:%M"),
                "end": timezone.localtime(clip_until).strftime("%m/%d %H:%M"), "sort": clip_from,
                "show_time": clip_from != start or clip_until != end})
        grouped: list[dict] = []
        for metric_key, metric_readings in groups.items():
            if len(metric_readings) > 1:
                for reading in metric_readings:
                    reading["show_time"] = True
            grouped.append({"key": metric_key, "readings": sorted(metric_readings, key=_reading_time)})
        output.append({**row, "metric_groups": grouped, "sources": sources})
    return output
