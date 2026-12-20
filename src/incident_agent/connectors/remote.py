"""Configured GET/HEAD resources and Airflow-style run metadata."""

import json
import os
import re
from urllib.parse import urlsplit
from urllib.request import Request

from ..gateway import Connector, HTTPInput, ReadOperation, ToolOutput
from ..net import fetch
from ..settings import HTTPResource


def http_resource(name: str, config: HTTPResource) -> Connector:
    """Create one read connector for a preconfigured endpoint with no redirects."""
    parsed = urlsplit(config.url)
    if (not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", name)
        or not parsed.hostname or parsed.username or parsed.password or parsed.fragment
        or (parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        ))):
        raise ValueError("Invalid configured HTTP resource")
    if config.bearer_env and parsed.scheme != "https":
        raise ValueError("Authenticated resources require HTTPS")

    def read(params: HTTPInput, deadline: float) -> ToolOutput:
        if params.resource != name:
            raise ValueError("Resource is outside this connector's allowlist")
        headers = {"Accept": "application/json, text/plain"}
        if config.bearer_env:
            headers["Authorization"] = "Bearer " + os.environ[config.bearer_env]
        status, body = fetch(Request(config.url, method=params.method, headers=headers), deadline)
        if status in {401, 403}:
            return ToolOutput(note=f"Configured source denied reader access (HTTP {status})")
        if not body:
            return ToolOutput(records=[{"http_status": status, "resource": name}])
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, ValueError):
            payload = body[:5000].decode("utf-8", "ignore")
        if isinstance(payload, dict) and isinstance(payload.get("dag_runs"), list):
            records = [
                {"entity": item.get("dag_id"), "timestamp": item.get("logical_date") or item.get("start_date"),
                 "status": item.get("state"), "run_id": item.get("dag_run_id"), "resource": name}
                for item in payload["dag_runs"][:12] if isinstance(item, dict)
            ]
        else:
            fields = ("entity", "status", "message", "timestamp", "event_kind", "reason")
            indexed = {key: payload[key] for key in fields
                       if isinstance(payload, dict) and isinstance(payload.get(key), str) and len(payload[key]) < 4000}
            records = [{**indexed, "http_status": status, "resource": name,
                        "body": payload if len(body) <= 10000 else "[RESPONSE TOO LARGE FOR EVIDENCE]"}]
        return ToolOutput(records=records)

    return Connector("http_" + name, f"Read configured {config.kind} resource {name} with GET or HEAD",
                     config.kind, ReadOperation.HTTP, read, service=parsed.hostname)
