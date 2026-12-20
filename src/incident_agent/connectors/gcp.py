"""Fixed Google Cloud read RPCs and BigQuery dry runs."""

from datetime import UTC, datetime, timedelta
import json
import os
import re
from urllib.parse import quote, urlencode
from urllib.request import Request

from ..gateway import Connector, ReadOperation, SearchInput, SQLInput, ToolOutput
from ..net import fetch
from ..safety import canonical
from ..settings import GCPSettings
from ..sql import checked_select

_TABLE = re.compile(r"^[a-zA-Z0-9_-]+\.[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+$")
_METRIC = re.compile(r"^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_./-]+$")


def _rpc(service: str, path: str, deadline: float, payload: dict | None = None) -> dict:
    # URL, verb and payload type come from fixed adapter code. The credential
    # should be issued to a separately provisioned least-privilege principal.
    headers = {"Authorization": f"Bearer {os.environ['GOOGLE_OAUTH_ACCESS_TOKEN']}",
               "Content-Type": "application/json"}
    request = Request(f"https://{service}{path}", headers=headers,
                      data=canonical(payload).encode() if payload is not None else None)
    status, body = fetch(request, deadline)
    if status != 200:
        raise ValueError(f"Cloud read rejected with status {status}")
    return json.loads(body)


def _time_range(params: SearchInput) -> tuple[str, str]:
    now = datetime.now(UTC)
    return (
        params.since or (now - timedelta(hours=1)).isoformat(),
        params.until or now.isoformat(),
    )


def _logging_record(entry: dict) -> dict:
    payload = entry.get("protoPayload") or entry.get("jsonPayload") or {}
    resource = entry.get("resource") or {}
    labels = resource.get("labels") or {}
    if not isinstance(payload, dict):
        payload = {"message": str(payload)}
    status = payload.get("status")
    error_message = status.get("message") if isinstance(status, dict) else None
    return {
        "timestamp": entry.get("timestamp"),
        "entity": labels.get("service_name") or labels.get("job_name") or resource.get("type"),
        "severity": entry.get("severity"),
        "status": status if isinstance(status, str) else None,
        "message": (entry.get("textPayload") or payload.get("message")
                    or error_message or payload.get("methodName")),
        "resource": resource,
        "payload": payload if len(canonical(payload)) <= 8000 else {"note": "Payload size exceeded"},
    }


def gcp_connectors(config: GCPSettings) -> list[Connector]:
    """Construct live observation adapters for one operator-configured project."""
    if any(not _TABLE.fullmatch(table) for table in config.bigquery_tables):
        raise ValueError("BigQuery table allowlist requires project.dataset.table identifiers")
    if any(not _METRIC.fullmatch(metric) for metric in config.metric_types):
        raise ValueError("Invalid Cloud Monitoring metric type")
    project = config.project

    def search_logs(params: SearchInput, deadline: float, audit: bool = False) -> ToolOutput:
        since, until = _time_range(params)
        clauses = [f"timestamp >= {json.dumps(since)}", f"timestamp <= {json.dumps(until)}"]
        if audit:
            clauses.append('log_id("cloudaudit.googleapis.com/activity") OR '
                           'log_id("cloudaudit.googleapis.com/system_event") OR '
                           'log_id("cloudaudit.googleapis.com/policy")')
        needles = params.entities[:4]
        if needles:
            clauses.append(" OR ".join(json.dumps(term) for term in needles))
        if params.query:
            clauses.append(json.dumps(params.query))
        result = _rpc("logging.googleapis.com", "/v2/entries:list", deadline, {
            "resourceNames": [f"projects/{project}"], "orderBy": "timestamp desc",
            "filter": " AND ".join(f"({clause})" for clause in clauses), "pageSize": params.limit,
        })
        return ToolOutput(records=[_logging_record(entry) for entry in result.get("entries", [])[:params.limit]],
                          note="Additional entries were available" if result.get("nextPageToken") else "")

    def policy(params: SearchInput, deadline: float) -> ToolOutput:
        result = _rpc("cloudresourcemanager.googleapis.com",
                      f"/v3/projects/{project}:getIamPolicy", deadline, {"options": {"requestedPolicyVersion": 3}})
        return ToolOutput(records=result.get("bindings", [])[:params.limit],
                          note="Project policy bindings only. Evaluate conditions and inheritance separately")

    def metrics(params: SearchInput, deadline: float) -> ToolOutput:
        since, until = _time_range(params)
        records = []
        for metric in config.metric_types[:4]:
            encoded = urlencode({"filter": f'metric.type = "{metric}"', "interval.startTime": since,
                                 "interval.endTime": until, "pageSize": params.limit, "view": "FULL"})
            result = _rpc("monitoring.googleapis.com", f"/v3/projects/{project}/timeSeries?{encoded}", deadline)
            for series in result.get("timeSeries", []):
                labels = series.get("resource", {}).get("labels", {})
                for point in series.get("points", [])[:params.limit]:
                    records.append({"metric": metric, "entity": labels.get("service_name") or labels.get("job_name"),
                                    "labels": labels, "timestamp": point.get("interval", {}).get("endTime"),
                                    "value": point.get("value")})
                    if len(records) >= params.limit:
                        return ToolOutput(records=records)
        return ToolOutput(records=records)

    def dryrun(params: SQLInput, deadline: float) -> ToolOutput:
        sql, tables, explain = checked_select(params.statement)
        service = "bigquery.googleapis.com"
        for table in sorted(tables):
            owner, dataset, name = (quote(part, safe="") for part in table.split("."))
            info = _rpc(service, f"/bigquery/v2/projects/{owner}/datasets/{dataset}/tables/{name}",
                        deadline)
            if info.get("type") != "TABLE" or any(
                field in info for field in ("externalDataConfiguration", "externalCatalogTableOptions",
                                            "biglakeConfiguration", "cloneDefinition", "snapshotDefinition")
            ):
                raise ValueError("Only approved native BigQuery tables are allowed")
        result = _rpc(service, f"/bigquery/v2/projects/{project}/queries", deadline,
                      {"query": sql, "useLegacySql": False, "dryRun": True,
                       "location": config.location})
        return ToolOutput(records=[{
            "mode": "explain_estimate" if explain else "dry_run",
            "tables": sorted(tables), "total_bytes_processed": result.get("totalBytesProcessed"),
            "schema": result.get("schema"), "errors": result.get("errors", []),
        }], note="Dry run only. Query was never materialized")

    connectors = [
        Connector("gcp_logs", "Search Google Cloud Logging for error and recovery observations",
                  "cloud_logging", ReadOperation.SEARCH, search_logs, service="logging.googleapis.com"),
        Connector("gcp_audit", "Read Google Cloud audit events for infrastructure and IAM changes",
                  "cloud_audit", ReadOperation.SEARCH, lambda params, deadline: search_logs(params, deadline, True),
                  service="logging.googleapis.com"),
        Connector("gcp_iam", "Read Google Cloud project IAM policy bindings",
                  "cloud_iam", ReadOperation.SEARCH, policy, service="cloudresourcemanager.googleapis.com"),
    ]
    if config.metric_types:
        connectors.append(Connector("gcp_metrics", "Read configured Google Cloud Monitoring time series",
                                    "cloud_monitoring", ReadOperation.SEARCH, metrics,
                                    service="monitoring.googleapis.com"))
    if config.bigquery_tables:
        connectors.append(Connector("bigquery", "Dry-run SELECT on approved native tables: "
                                    + ", ".join(config.bigquery_tables), "bigquery",
                                    ReadOperation.SQL, dryrun, service="bigquery.googleapis.com",
                                    tables=frozenset(config.bigquery_tables)))
    return connectors
