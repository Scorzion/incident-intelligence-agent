"""Deterministic investigation over generic operational record shapes."""

import json
import re
from typing import Any

from .engine import search_arguments
from .playbooks import match_playbooks
from .safety import NEUTRALIZED

_FAILURE_STATES = frozenset({
    "failed", "error", "denied", "degraded", "unavailable", "stalled", "invalid",
    "throttled", "timeout", "failing", "outage", "exposed", "dropped", "blocked",
})
_HEALTHY_STATES = frozenset({"healthy", "success", "succeeded", "normal", "on_time", "ok", "pass", "passed"})
_MONITOR_STATES = frozenset({"misconfigured", "maintenance", "suppressed", "transient", "recovered"})
_ERROR_TEXT = re.compile(
    r"\b(?:fatal|exception|denied|timed? ?out|unavailable|throttl\w+|"
    r"failed\b|failure\b|invalid\b|unreachable\b|http (?:429|5\d\d))", re.I
)
_NEGATED = re.compile(r"\b(?:no|zero|without) (?:errors?|failures?|impact|failed|timeouts?)\b", re.I)
_INDEPENDENT_CHECK = re.compile(r"\b(?:passed|healthy|succeeded|within baseline|on time|normal)\b", re.I)


def record_of(item: dict) -> dict:
    """Normalize the connector's model-facing record shape."""
    record = item["record"]
    return record if isinstance(record, dict) else {"message": str(record)}


def message_of(item: dict) -> str:
    """Select a human-readable observation from the source record."""
    record = record_of(item)
    message = next((
        record[key] for key in ("reason", "message", "description", "summary", "excerpt")
        if isinstance(record.get(key), str) and record[key] not in {"", NEUTRALIZED}
    ), None)
    if message:
        return message[:640]
    state, entity = state_of(item), record.get("entity") or item["source"]
    return f"{entity} reported {state}" if state else ""


def state_of(item: dict) -> str:
    """Use recorded state values where present."""
    record = record_of(item)
    return str(record.get("status") or record.get("state") or "").casefold().replace("-", "_")


def failed(item: dict) -> bool:
    """Recognize generic failures without baking in incident identifiers."""
    record = record_of(item)
    state = state_of(item)
    if state in _FAILURE_STATES:
        return True
    if state in _HEALTHY_STATES | _MONITOR_STATES:
        return False
    severity = str(record.get("severity") or record.get("level") or "").casefold()
    status = record.get("http_status")
    if (severity in {"error", "critical", "alert", "emergency", "fatal"}
        or isinstance(status, int) and (status == 429 or status >= 500)):
        return True
    text = message_of(item)
    return bool(_ERROR_TEXT.search(text) and not _NEGATED.search(text))


def healthy(item: dict) -> bool:
    """Look for affirmative health checks before claiming a false alarm."""
    if failed(item) or state_of(item) in _MONITOR_STATES:
        return False
    return state_of(item) in _HEALTHY_STATES or bool(_INDEPENDENT_CHECK.search(message_of(item)))


def monitor_explanation(item: dict) -> bool:
    """Recognize an explicit alert or maintenance explanation."""
    return state_of(item) in _MONITOR_STATES and not failed(item)


def _board(context: dict, signal_text: str) -> list[dict]:
    observations = context["observations"]
    bad = [item for item in observations if failed(item)]
    good = [item for item in observations if healthy(item)]
    explanations = [item for item in observations if monitor_explanation(item)]
    playbooks = match_playbooks(signal_text + " " + " ".join(map(message_of, bad)), context["playbooks"])
    candidates = []
    for book in playbooks[:3]:
        support = [item["id"] for item in bad if
                   any(term in message_of(item).casefold() for term in book["terms"])][:6]
        candidates.append({"hypothesis": book["hypothesis"], "prior": .45, "supporting_ids": support,
                           "contradicting_ids": [], "status": "supported" if support else "open"})
    if not candidates:
        candidates.append({"hypothesis": "An observed component stopped meeting its expected behavior",
                           "prior": .55, "supporting_ids": [item["id"] for item in bad[:6]],
                           "contradicting_ids": [], "status": "supported" if bad else "open"})
    independent_healthy = [
        item for item in good
        if any(other["source"] != item["source"] for other in explanations)
    ]
    candidates.append({"hypothesis": "The signal reflects a monitoring condition without platform impact",
                       "prior": .35, "supporting_ids": [item["id"] for item in (explanations + independent_healthy)[:6]],
                       "contradicting_ids": [item["id"] for item in bad[:6]],
                       "status": "rejected" if bad else "supported" if independent_healthy else "open"})
    for hint in context["hints"][:2]:
        try:
            decoded = json.loads(hint)
        except ValueError:
            continue
        if isinstance(decoded, dict):
            suggested = decoded.get("hint") or decoded.get("summary")
            if isinstance(suggested, str):
                candidates.append({"hypothesis": "Historical hint to verify. " + suggested[:450],
                                   "prior": .25, "supporting_ids": [], "contradicting_ids": [], "status": "open"})
    return candidates


def plan(context: dict) -> dict:
    """Select complementary observations before targeted follow-up."""
    signal = context["signal"]
    signal_text = f"{signal['title']} {signal['detail']}"
    board = _board(context, signal_text)
    entities = list(signal["entities"])
    for edge in context["dependencies"]:
        if edge["downstream"] in entities and edge["upstream"] not in entities:
            entities.append(edge["upstream"])
    read_order = {
        "logs": 0, "gcp_logs": 0, "metrics": 1, "gcp_metrics": 1, "pipeline": 2, "lineage": 3,
        "warehouse": 4, "audit": 5, "gcp_audit": 5, "iam": 6, "gcp_iam": 6, "git": 7,
        "git_history": 7, "config": 8, "http": 9, "tickets": 10, "memory": 11,
    }
    attempted = {call["tool"] for call in context["calls"]}
    requests = []
    for tool in sorted(context["catalog"], key=lambda entry: (read_order.get(entry["name"], 9), entry["name"])):
        name = tool["name"]
        if name in attempted:
            continue
        params = tool["arguments"]
        if "entities" in params:
            query = signal["title"] if tool["hint_only"] else ""
            args = search_arguments(context, entities=entities, query=query)
        elif "revision" in params:
            args = {"action": "log"}
        elif "resource" in params and name.startswith("http_"):
            args = {"resource": name.removeprefix("http_"), "method": "GET"}
        else:
            continue
        requests.append({"tool": name, "args": args,
                         "rationale": tool["description"].split(":")[0][:250]})
        if len(requests) == min(4, context["steps_left"]):
            break
    if not requests and entities != signal["entities"]:
        for tool in context["catalog"]:
            name = tool["name"]
            args = search_arguments(context, entities=entities)
            if ("entities" in tool["arguments"] and not tool["hint_only"]
                and not any(call["tool"] == name and call["args"] == args for call in context["calls"])):
                requests.append({"tool": name, "args": args, "rationale": "Compare linked upstream entities"})
            if len(requests) == min(3, context["steps_left"]):
                break
    return {"requests": requests, "hypotheses": board, "stop": not requests,
            "summary": ("Compare independent observations with the active hypotheses."
                        if requests else "Available read sources have been checked.")}


def respond(stage: str, context: dict[str, Any]) -> dict[str, Any]:
    """Respond deterministically using observations and the run's playbooks."""
    if stage == "plan":
        return plan(context)
    from .diagnosis import mock_draft, mock_skeptic

    if stage == "diagnose":
        return mock_draft(context)
    if stage == "skeptic":
        return mock_skeptic(context)
    raise ValueError("Unknown mock stage")
