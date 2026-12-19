from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe
import re
from datetime import datetime

from weather_data.guest_presentation import group_guest_results

register = template.Library()
register.filter("group_guest_results", group_guest_results)


@register.filter
def unique_guest_sources(results):
    seen = {}
    output = []
    for row in group_guest_results(results):
        sources = list(row["sources"])
        if row.get("observation"):
            sources.append(row["observation"])
        for source in sources:
            key = (source.get("source"), source.get("published_at"), source.get("data_kind"))
            if key not in seen:
                entry = dict(source)
                entry["limitations"] = list(source.get("limitations") or [])
                entry["locations"] = []
                seen[key] = entry
                output.append(entry)
            entry = seen[key]
            location = source.get("location")
            if location and location not in entry["locations"]:
                entry["locations"].append(location)
            for limitation in source.get("limitations") or []:
                if limitation not in entry["limitations"]:
                    entry["limitations"].append(limitation)
    return output


@register.filter
def friendly_time(value):
    try:
        return datetime.fromisoformat(str(value)).strftime("%m/%d %H:%M")
    except (TypeError, ValueError):
        return value or "待確認"


@register.filter
def assistant_format(value):
    """僅支援標題、清單與粗體；所有模型文字先進行 HTML 跳脫。"""
    parts = []
    list_items: list[str] = []

    def inline(text):
        return re.sub(r"\*\*([^*\n]{1,200})\*\*", r"<strong>\1</strong>", str(escape(text)))

    def flush():
        if list_items:
            parts.append("<ul>" + "".join(f"<li>{item}</li>" for item in list_items) + "</ul>")
            list_items.clear()

    for line in str(value or "").replace("\\r\\n", "\n").replace("\\n", "\n").splitlines():
        stripped = line.strip()
        if re.match(r"^[-*]\s+", stripped):
            list_items.append(inline(re.sub(r"^[-*]\s+", "", stripped)))
            continue
        flush()
        if not stripped:
            continue
        if re.match(r"^#{1,3}\s+", stripped):
            parts.append("<h4>" + inline(re.sub(r"^#{1,3}\s+", "", stripped)) + "</h4>")
        else:
            parts.append("<p>" + inline(stripped) + "</p>")
    flush()
    return mark_safe("".join(parts))
