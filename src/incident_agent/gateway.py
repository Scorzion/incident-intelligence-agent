"""The only execution boundary for investigator-requested reads."""

from dataclasses import dataclass, replace
from enum import StrEnum
import logging
from queue import Empty, Queue
from threading import Thread
from time import monotonic
from types import MappingProxyType
from typing import Annotated, Any, Callable

from pydantic import Field, JsonValue, ValidationError, field_validator

from .evidence import EvidenceLedger, digest
from .models import Evidence, Model
from .safety import canonical, sanitize
from .sql import SQLDenied, checked_select

_LOG = logging.getLogger(__name__)


class ReadOperation(StrEnum):
    SEARCH = "search"
    SQL = "sql"
    GIT = "git"
    HTTP = "http"


class SearchInput(Model):
    entities: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=12)
    query: str = Field(default="", max_length=200)
    since: str | None = Field(default=None, max_length=40)
    until: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=6, ge=1, le=20)

    @field_validator("since", "until")
    @classmethod
    def valid_window(cls, value: str | None) -> str | None:
        from datetime import datetime

        if value is not None:
            datetime.fromisoformat(value)
        return value


class HTTPInput(Model):
    resource: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    method: str = "GET"


class SQLInput(Model):
    statement: str = Field(min_length=1, max_length=4000)


class GitInput(Model):
    action: str = "log"
    revision: str = Field(default="HEAD", pattern=r"^(HEAD|[a-f0-9]{7,64})$")
    base: str | None = Field(default=None, pattern=r"^[a-f0-9]{7,64}$")
    path: str | None = Field(default=None, max_length=250)
    query: str | None = Field(default=None, max_length=200)


_SCHEMAS: dict[ReadOperation, type[Model]] = {
    ReadOperation.SEARCH: SearchInput, ReadOperation.HTTP: HTTPInput,
    ReadOperation.SQL: SQLInput, ReadOperation.GIT: GitInput,
}


class ToolOutput(Model):
    records: list[JsonValue] = Field(default_factory=list, max_length=20)
    note: str = Field(default="", max_length=1000)


class PolicyDenied(ValueError):
    """A proposed call cannot cross the read-only boundary."""


@dataclass(frozen=True)
class Connector:
    """Trusted adapter metadata, typed inputs and output, and read implementation."""

    name: str
    description: str
    source: str
    operation: ReadOperation
    read: Callable[[Model, float], ToolOutput]
    read_only: bool = True
    service: str | None = None
    hint_only: bool = False
    tables: frozenset[str] = frozenset()
    redact: Callable[[JsonValue], JsonValue] | None = None

    def catalog_entry(self) -> dict[str, Any]:
        """Describe a permitted operation in the planner's tool catalog."""
        return {
            "name": self.name, "description": self.description,
            "input_schema": _SCHEMAS[self.operation].model_json_schema(),
            "output_schema": ToolOutput.model_json_schema(), "read_only": True,
            "hint_only": self.hint_only,
        }


@dataclass(frozen=True)
class ReadResult:
    call_id: str
    tool: str
    status: str
    arguments: dict[str, Any]
    evidence: tuple[Evidence, ...] = ()
    records: tuple[Any, ...] = ()
    note: str = ""
    result_digest: str = ""
    injection_detected: bool = False
    security_evidence: Evidence | None = None


def within(deadline: float, action: Callable[[], Any]) -> Any:
    """Return a single bounded operation within the shared wall-clock deadline."""
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    completion: Queue[tuple[bool, Any]] = Queue(maxsize=1)

    def invoke() -> None:
        try:
            completion.put((True, action()))
        except Exception as error:
            completion.put((False, error))

    Thread(target=invoke, daemon=True).start()
    try:
        ok, result = completion.get(timeout=remaining)
    except Empty:
        raise TimeoutError from None
    if not ok:
        raise result
    return result


class ToolGateway:
    """Allowlist installed connectors, validate inputs, and audit every attempt."""

    def __init__(self, connectors: list[Connector], ledger: EvidenceLedger):
        allowed = {tool.name: tool for tool in connectors if tool.read_only and tool.operation in _SCHEMAS}
        if len({tool.name for tool in connectors}) != len(connectors):
            raise ValueError("Duplicate connector name")
        self._allowed = MappingProxyType(allowed)
        self.ledger = ledger
        self.calls: list[ReadResult] = []
        self.services: set[str] = set()

    @property
    def catalog(self) -> list[dict[str, Any]]:
        return [tool.catalog_entry() for tool in self._allowed.values()]

    def _authorize(self, connector: Connector | None, args: dict[str, Any]) -> Model:
        if connector is None:
            raise PolicyDenied("Tool is outside the read allowlist")
        try:
            parsed = _SCHEMAS[connector.operation].model_validate(args)
        except ValidationError:
            raise PolicyDenied("Tool arguments fail the read schema") from None
        if isinstance(parsed, HTTPInput) and parsed.method not in {"GET", "HEAD"}:
            raise PolicyDenied("HTTP method is outside the read allowlist")
        if isinstance(parsed, SQLInput):
            rendered, tables, explain = checked_select(parsed.statement)
            if tables - connector.tables:
                raise PolicyDenied("SQL references a table outside the read allowlist")
            parsed = SQLInput(statement=("EXPLAIN " if explain else "") + rendered)
        if isinstance(parsed, GitInput):
            if parsed.action not in {"log", "show", "diff", "blame", "grep"}:
                raise PolicyDenied("Git action is outside the read allowlist")
            if parsed.path and (
                parsed.path.startswith(("/", "-", ":"))
                or any(part in {"..", ".git", ""} for part in parsed.path.split("/"))
                or any(char in parsed.path for char in "\\:*?[")
            ):
                raise PolicyDenied("Git path is outside the read allowlist")
            if (parsed.action == "diff" and not parsed.base
                or parsed.action == "blame" and not parsed.path
                or parsed.action == "grep" and not parsed.query):
                raise PolicyDenied("Git read is missing a required argument")
        return parsed

    def call(self, name: str, args: dict[str, Any], deadline: float) -> ReadResult:
        """Run a permitted read and capture its sanitized results in the ledger."""
        call_id = f"T{len(self.calls) + 1:04d}"
        clean_args, flagged = sanitize(args)
        clean_name, name_flag = sanitize(name)
        connector = self._allowed.get(name)
        try:
            if flagged or name_flag:
                raise PolicyDenied("Instruction-like tool arguments were blocked")
            parsed = self._authorize(connector, clean_args)
        except (PolicyDenied, SQLDenied) as error:
            result = ReadResult(call_id, clean_name, "blocked", clean_args, note=str(error),
                                injection_detected=flagged or name_flag)
        else:
            assert connector is not None
            try:
                def read() -> ToolOutput:
                    return ToolOutput.model_validate(connector.read(parsed, deadline))

                if monotonic() >= deadline:
                    raise TimeoutError
                if connector.service:
                    self.services.add(connector.service)
                output = within(deadline, read)
                note, note_flag = sanitize(output.note)
                evidence, records = [], []
                for record in output.records:
                    if connector.redact:
                        record = connector.redact(record)
                    if connector.hint_only:
                        clean_record, record_flag = sanitize(record)
                        records.append(clean_record)
                        note_flag |= record_flag
                    else:
                        item, clean_record = self.ledger.capture(connector.source, call_id, record)
                        evidence.append(item)
                        records.append(clean_record)
                        note_flag |= item.injection_detected
                bounded_records = tuple(records)
                result = ReadResult(call_id, clean_name, "ok", clean_args, tuple(evidence), bounded_records,
                                    note, digest(canonical(records).encode()), note_flag)
            except TimeoutError:
                result = ReadResult(call_id, clean_name, "timeout", clean_args, note="Read deadline reached")
            except Exception:
                result = ReadResult(call_id, clean_name, "unavailable", clean_args,
                                    note="Source could not be read with the configured access")
        if result.injection_detected and not any(item.injection_detected for item in result.evidence):
            item, _ = self.ledger.capture("tool_gateway", call_id, {
                "event_kind": "instruction_neutralized", "tool": clean_name,
                "status": result.status, "action": "Removed instruction-like content at the read boundary",
            })
            result = replace(result, security_evidence=item)
        self.calls.append(result)
        _LOG.log(logging.WARNING if result.status == "blocked" else logging.INFO,
                 "tool_call %s", canonical({"id": call_id, "tool": clean_name, "status": result.status,
                                             "reason": result.note if result.status == "blocked" else ""}))
        return result
