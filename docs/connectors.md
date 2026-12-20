# Connector guide

The operator installs and scopes trusted adapters. The model sees typed tool descriptions and requests reads by name. The gateway authorizes, audits, masks, and records the returned observations.

| Source | Offline or local | Live adapter |
| --- | --- | --- |
| Application logs | JSON, JSONL, or text | Cloud Logging entries list |
| Metrics | JSON or JSONL | Configured Cloud Monitoring time series |
| Warehouse | Metadata export and immutable SQLite SELECT/EXPLAIN | BigQuery SELECT dry run on approved native tables |
| Pipeline | Airflow/Composer-style run export | Configured GET of Airflow DAG runs |
| Audit and IAM | Audit events and policy exports | Cloud audit log listing and project IAM policy read |
| Git | Commit exports or a local Git repository | Read a local checkout through log, show, diff, blame, and fixed-string grep |
| Config and IaC | Fixed JSON or text snapshots | Read a configured local export or Git commit |
| Tickets and past incidents | Ticket export and BM25 memory hints | Configured ticket API GET |
| HTTP and lineage | Response snapshots and dependency edge exports | Configured HTTP GET/HEAD |

## Source formats

Each file in `[files]` is an operator-selected regular file. JSON can be an object, an array, or an object with a `records` array. JSONL contains one event per line. Plain text contains one log or config record per line. Useful interoperable event fields are `timestamp`, `entity`, `status`, `event_kind`, `message`, `reason`, and `impact`. Lineage records use `upstream` and `downstream`. Use timezone offsets on timestamps. Context-matching and chronology also work when these fields are partially unavailable.

## Credentialed reads

- Give the runtime a short-lived `GOOGLE_OAUTH_ACCESS_TOKEN` from a dedicated least-privilege principal. Use Logging Viewer or narrower log-view permissions, Monitoring Viewer, and project `resourcemanager.projects.getIamPolicy` only when needed. Some Data Access logs require additional private-log access. BigQuery requires access to the configured table metadata and the permissions BigQuery checks for the requested dry run. Restrict data access to explicitly approved tables and use a dedicated query project. [Cloud Logging IAM](https://docs.cloud.google.com/logging/docs/access-control), [Cloud Monitoring IAM](https://docs.cloud.google.com/monitoring/access-control), [IAM policy method](https://docs.cloud.google.com/resource-manager/reference/rest/v3/projects/getIamPolicy), [BigQuery job and data permissions](https://docs.cloud.google.com/bigquery/docs/access-control).
- The Cloud Logging list and Resource Manager IAM read RPCs use fixed POST routes because their APIs require that transport method. BigQuery sends a fixed `dryRun: true` request and never submits a materializing query. Generic HTTP reads accept GET and HEAD only and do not follow redirects. [Logging entries list](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/entries/list), [Monitoring time series](https://docs.cloud.google.com/monitoring/api/ref_v3/rest/v3/projects.timeSeries/list), [BigQuery query method](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/query).
- For Airflow/Composer, configure an HTTPS DAG-run list URL in `[http.NAME]`, set `kind = "pipeline"`, and provide an appropriate reader credential in the named `bearer_env`. Use a fixed read endpoint for tickets and dependencies. The configured route controls which data can be requested.

## Add an adapter

Use an existing gateway operation shape and return bounded `ToolOutput` records. The adapter should bind paths, scopes, destinations, and required credentials at registration. Place the implementation in `src/incident_agent/connectors/`, register it from trusted configuration, and test both the successful read and rejected arguments. This fixed JSONL reader also works for a custom system that can export evidence.

```python
from pathlib import Path

from incident_agent.gateway import Connector, ReadOperation, SearchInput, ToolOutput
from incident_agent.connectors.local import file_records


def register_catalog_events(export: Path) -> Connector:
    """Expose catalog events from one operator-configured export."""
    def read(params: SearchInput, deadline: float) -> ToolOutput:
        rows = file_records(export)
        rows = [
            row for row in rows
            if isinstance(row, dict)
            and (not params.entities or row.get("entity") in params.entities)
        ]
        return ToolOutput(records=rows[:params.limit])

    return Connector(
        "catalog_events", "Read catalog update events", "catalog",
        ReadOperation.SEARCH, read,
    )
```

A custom `redact` hook may remove domain-specific fields before the shared redactor and the evidence ledger see them. Mark memory adapters `hint_only=True` so their records can suggest checks without becoming citations. Add a new operation shape only after its authorizer and write-blocking tests exist.
