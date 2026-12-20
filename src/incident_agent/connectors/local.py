"""Fixture and local read adapters for all evidence sources."""

from datetime import datetime
import json
import math
from pathlib import Path
import re
import sqlite3
from contextlib import closing
from time import monotonic

from sqlglot import transpile

from ..evidence import observed_time
from ..gateway import Connector, ReadOperation, SearchInput, SQLInput, ToolOutput
from ..models import utc
from ..safety import canonical

DESCRIPTIONS = {
    "logs": "Search application and job logs for failures, component behavior, and recovery",
    "metrics": "Read measurements, alert baselines, and customer impact around the signal",
    "pipeline": "Read orchestrator run and task status, upstream events, retries, and recovery",
    "warehouse": "Read warehouse metadata, job errors, schemas, and data quality observations",
    "audit": "Search cloud audit events, configuration changes, and provider status",
    "iam": "Read identity and access policy observations",
    "git": "Read commit and deployment history, diffs, and code observations",
    "config": "Read configured snapshots of service or infrastructure configuration",
    "tickets": "Read incident and maintenance ticket history",
    "http": "Read known dependency responses and health endpoint snapshots",
    "lineage": "Read upstream and downstream dependency edges and service graph",
    "memory": "Retrieve previous incident hints using BM25. Hints cannot be cited",
}
_WORD = re.compile(r"[a-z0-9][a-z0-9_.-]*", re.I)
_TIMESTAMP = re.compile(r"^\[?(\d{4}-\d{2}-\d{2}[T ][\d:.]+(?:Z|[+-]\d{2}:\d{2})?)")


def file_records(path: Path) -> list:
    """Read JSON, JSONL, or line-oriented text from an operator-selected file."""
    if not path.is_file():
        raise ValueError("Configured source must be a regular file")
    with path.open("rb") as source:
        body = source.read(2_000_001)
    if len(body) > 2_000_000:
        raise ValueError("Configured source exceeds its byte limit")
    text = body.decode("utf-8")
    if path.suffix == ".json":
        values = json.loads(text)
        if isinstance(values, dict) and isinstance(values.get("records"), list):
            return values["records"]
        return values if isinstance(values, list) else [values]
    if path.suffix in {".jsonl", ".ndjson"}:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    events = []
    for line in text.splitlines():
        if line.strip():
            record = {"message": line[:6000]}
            if match := _TIMESTAMP.match(line):
                record["timestamp"] = match[1]
            events.append(record)
    return events


def _rank_memory(records: list, query: str) -> list:
    """Rank prior reports using term frequency and document rarity."""
    terms = set(_WORD.findall(query.lower()))
    tokens = [_WORD.findall(canonical(record).lower()) for record in records]
    if not tokens or not terms:
        return []
    average = sum(map(len, tokens)) / len(tokens) or 1
    df = {term: sum(term in document for document in tokens) for term in terms}
    scores = []
    for index, document in enumerate(tokens):
        score = sum(
            math.log1p((len(tokens) - df[term] + .5) / (df[term] + .5))
            * (document.count(term) * 2.2) / (document.count(term) + 1.2 * (.25 + .75 * len(document) / average))
            for term in sorted(terms)
        )
        if score:
            scores.append((-score, index))
    return [records[index] for _, index in sorted(scores)]


def local_file(name: str, path: Path) -> Connector:
    """Create a read connector scoped to one fixed fixture or platform export."""
    def search(params: SearchInput, deadline: float) -> ToolOutput:
        records = file_records(path)
        if name == "memory":
            matches = _rank_memory(records, " ".join([params.query, *params.entities]))
        else:
            since = utc(datetime.fromisoformat(params.since)) if params.since else None
            until = utc(datetime.fromisoformat(params.until)) if params.until else None
            terms = set(_WORD.findall(params.query.lower()))
            entity_terms = {entity.casefold() for entity in params.entities}
            matches = []
            for record in records:
                if monotonic() >= deadline:
                    raise TimeoutError
                serialized = canonical(record).casefold()
                if len(serialized) > 12_000:
                    continue
                timestamp = observed_time(record)
                if timestamp and ((since and timestamp < since) or (until and timestamp > until)):
                    continue
                if entity_terms:
                    declared = set()
                    if isinstance(record, dict):
                        declared = {
                            str(record[key]).casefold() for key in ("entity", "upstream", "downstream")
                            if record.get(key)
                        }
                    if declared and declared.isdisjoint(entity_terms):
                        continue
                    if not declared and any(entity in serialized for entity in entity_terms):
                        relevance = 2
                    else:
                        relevance = int(bool(declared))
                else:
                    relevance = 0
                if terms and terms.isdisjoint(_WORD.findall(serialized)):
                    continue
                matches.append((-relevance, -(timestamp.timestamp() if timestamp else 0), len(matches), record))
            matches = [record for _, _, _, record in sorted(matches)]
        return ToolOutput(records=matches[:params.limit],
                          note="No matching records in the configured source" if not matches else "")

    return Connector(name, DESCRIPTIONS[name], name, ReadOperation.SEARCH, search,
                     hint_only=name == "memory")


def local_sql(path: Path, tables: list[str]) -> Connector:
    """Read approved tables from an immutable SQLite snapshot."""
    def query(params: SQLInput, deadline: float) -> ToolOutput:
        explain = params.statement.startswith("EXPLAIN ")
        sql = params.statement.removeprefix("EXPLAIN ")
        rendered = transpile(sql, read="bigquery", write="sqlite")[0]
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as connection:
            connection.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
            cursor = connection.execute(("EXPLAIN QUERY PLAN " if explain else "") + rendered)
            columns = [item[0] for item in cursor.description]
            rows = cursor.fetchmany(12)
        data = [{key: value if not isinstance(value, bytes) else "[BINARY]"
                 for key, value in zip(columns, row)} for row in rows]
        return ToolOutput(records=[row for row in data if len(canonical(row)) <= 12000],
                          note="No matching rows" if not data else "")

    return Connector("sql", "Run SELECT or EXPLAIN on approved snapshot tables: " + ", ".join(tables),
                     "warehouse", ReadOperation.SQL, query, tables=frozenset(tables))
