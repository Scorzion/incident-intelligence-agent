"""Normalize one bounded alert, ticket, metric payload, or log snippet."""

from datetime import datetime
import json
import re
from typing import Any

from .evidence import observed_time
from .models import Signal
from .safety import canonical, sanitize

_MAX_LENGTH = 65536
_LABEL = re.compile(r"(?i)\b(?:entity|service|component|dag_id|job_id)\s*[:=]\s*([\w.-]{1,200})")
_TIME = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ][\d:.]+(?:Z|[+-]\d{2}:\d{2})?")


def _first(value: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        if isinstance(value.get(key), (str, int, float)) and value[key] != "":
            return str(value[key])
    return ""


def _kind(data: dict[str, Any]) -> str:
    supplied = _first(data, ("kind", "type", "signal_type")).lower().replace("-", "_")
    categories = {
        "alert": ("alert", "alertname", "alert_name", "alarm", "notification"),
        "job": ("job", "failed_job", "dag_run", "dag_id", "job_id", "pipeline"),
        "metric": ("metric", "metric_anomaly", "metric_name"),
        "ticket": ("ticket", "issue", "ticket_id"),
    }
    for kind, candidates in categories.items():
        if supplied in candidates or any(key in data for key in candidates):
            return kind
    return "text"


def _entities(data: dict) -> list[str]:
    items = data.get("entities") or []
    if isinstance(items, str):
        items = [items]
    entities = [item for item in items if isinstance(item, str)] if isinstance(items, list) else []
    fields = ("entity", "service", "component", "dag_id", "job_id", "resource_name", "dependency")
    for bag in (data, data.get("labels"), data.get("resource")):
        if isinstance(bag, dict):
            entities.extend(str(bag[key]) for key in fields if isinstance(bag.get(key), (str, int)))
    return list(dict.fromkeys(item.strip()[:200] for item in entities if item.strip()))[:20]


def observe(raw: str) -> tuple[Signal, bool]:
    """Normalize and mask raw signal text before it enters a run."""
    if not raw.strip() or len(raw.encode()) > _MAX_LENGTH:
        raise ValueError("Provide one non-empty signal no larger than 64 KiB")
    try:
        value = json.loads(raw)
    except ValueError:
        value = raw
    if isinstance(value, list) or not isinstance(value, (str, dict)):
        raise ValueError("Provide exactly one signal as JSON object or text")
    # Common alert envelopes can carry multiple signals. Reject ambiguous batches.
    if isinstance(value, dict) and isinstance(value.get("alerts"), list):
        if len(value["alerts"]) != 1 or not isinstance(value["alerts"][0], dict):
            raise ValueError("Provide exactly one alert")
        value = {**{key: item for key, item in value.items() if key != "alerts"}, **value["alerts"][0]}
    clean, injection = sanitize(value)
    if isinstance(clean, str):
        match = _TIME.search(clean)
        timestamp = None
        if match:
            try:
                timestamp = datetime.fromisoformat(match[0])
            except ValueError:
                pass
        return Signal(title=clean.splitlines()[0][:1000] or "Text signal", detail=clean[:16000],
                      observed_at=timestamp, entities=list(dict.fromkeys(_LABEL.findall(clean)))[:20]), injection
    annotations = clean.get("annotations") or {}
    labels = clean.get("labels") or {}
    title_keys = ("title", "summary", "name", "alertname", "subject", "event")
    title = (_first(clean, title_keys)
             or _first(annotations if isinstance(annotations, dict) else {}, title_keys)
             or _first(labels if isinstance(labels, dict) else {}, title_keys)
             or "Incoming signal")
    detail = (_first(clean, ("detail", "description", "message", "body", "text", "log"))
              or _first(annotations if isinstance(annotations, dict) else {}, ("description", "message")))
    timestamp = observed_time(clean)
    if timestamp is None:
        timestamp = observed_time({"timestamp": _first(clean, ("startsAt", "created_at", "triggered_at"))})
    attrs = {key: clean[key] for key in ("severity", "status", "metric", "value", "threshold", "unit", "region")
             if key in clean and isinstance(clean[key], (str, float, int, bool))}
    return Signal(kind=_kind(clean), title=title[:1000], detail=(detail or canonical(clean))[:16000],
                  observed_at=timestamp, entities=_entities(clean), attributes=attrs), injection
