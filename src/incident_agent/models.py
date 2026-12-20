"""Shared contracts for investigation, diagnosis, and later human review."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Model(BaseModel):
    """Default contract for artifacts and model responses."""

    model_config = ConfigDict(extra="forbid")


def utc(value: datetime) -> datetime:
    """Normalize an observed time to UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Signal(Model):
    kind: Literal["alert", "job", "metric", "ticket", "text"] = "text"
    title: str = Field(min_length=1, max_length=1000)
    detail: str = Field(default="", max_length=16000)
    observed_at: datetime | None = None
    entities: list[str] = Field(default_factory=list, max_length=20)
    attributes: dict[str, Any] = Field(default_factory=dict)

    @field_validator("observed_at")
    @classmethod
    def normalize_time(cls, value: datetime | None) -> datetime | None:
        return utc(value) if value else None


class Evidence(Model):
    id: str = Field(pattern=r"^E[0-9]{4}$")
    source: str
    tool_call_id: str = Field(pattern=r"^(?:T[0-9]{4}|INTAKE)$")
    retrieved_at: datetime
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    excerpt: str = Field(min_length=1)
    raw_artifact: str = Field(pattern=r"^artifacts/E[0-9]{4}\.json$")
    observed_at: datetime | None = None
    injection_detected: bool = False


EvidenceIds = Annotated[list[str], Field(min_length=1, max_length=16)]
Probability = Annotated[float, Field(ge=0, le=1)]


class Claim(Model):
    text: str = Field(min_length=1, max_length=2000)
    evidence_ids: EvidenceIds


class Hypothesis(Model):
    hypothesis: str = Field(min_length=1, max_length=1000)
    prior: Probability = 0.5
    supporting_ids: list[str] = Field(default_factory=list, max_length=16)
    contradicting_ids: list[str] = Field(default_factory=list, max_length=16)
    status: Literal["open", "supported", "rejected"] = "open"

    @model_validator(mode="after")
    def cited_status(self) -> "Hypothesis":
        if self.status == "supported" and not self.supporting_ids:
            raise ValueError("A supported hypothesis needs supporting evidence")
        if self.status == "rejected" and not self.contradicting_ids:
            raise ValueError("A rejected hypothesis needs contradicting evidence")
        return self


class Outcome(StrEnum):
    INCIDENT = "incident"
    FALSE_ALARM = "false_alarm"
    INCONCLUSIVE = "inconclusive"


class Confidence(Model):
    score: Probability
    level: Literal["high", "medium", "low"]
    rationale: str

    @model_validator(mode="after")
    def consistent_level(self) -> "Confidence":
        expected = "high" if self.score >= .8 else "medium" if self.score >= .55 else "low"
        if self.level != expected:
            raise ValueError("Confidence level does not match the rubric")
        return self


class MissingEvidence(Model):
    needed: str = Field(min_length=1, max_length=1000)
    tool_or_access: str = Field(min_length=1, max_length=500)


class Diagnosis(Model):
    outcome: Outcome
    domains: list[str] = Field(min_length=1, max_length=10)
    severity: Literal["critical", "high", "medium", "low", "unknown"]
    severity_rationale: str
    triage: Claim | None = None
    root_cause: Claim | None = None
    causal_chain: list[Claim] = Field(default_factory=list, max_length=12)
    alternatives: list[Hypothesis] = Field(default_factory=list, max_length=12)
    blast_radius: list[Claim] = Field(default_factory=list, max_length=12)
    confidence: Confidence
    missing_evidence: list[MissingEvidence] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def evidence_required(self) -> "Diagnosis":
        if self.outcome != Outcome.INCONCLUSIVE and self.triage is None:
            raise ValueError("A conclusive outcome requires a cited triage finding")
        if self.root_cause and not self.causal_chain:
            raise ValueError("A root cause needs a cited causal chain")
        if self.causal_chain and not self.root_cause:
            raise ValueError("A causal chain needs a cited root cause")
        if self.outcome == Outcome.FALSE_ALARM and self.root_cause:
            raise ValueError("A false alarm has no platform root cause")
        if self.outcome == Outcome.INCIDENT and not self.root_cause and not self.missing_evidence:
            raise ValueError("Missing cause requires an evidence gap")
        if self.outcome == Outcome.INCONCLUSIVE and (self.root_cause or not self.missing_evidence):
            raise ValueError("An inconclusive diagnosis requires an evidence gap")
        return self


class TimelineEvent(Model):
    observed_at: datetime
    event: Claim


class Dependency(Model):
    upstream: str
    downstream: str
    evidence_ids: EvidenceIds


class Recommendation(Model):
    steps: list[str]
    risks: list[str]
    impact: str
    pre_checks: list[str]
    post_checks: list[str]
    rollback: list[str]
    prevention: list[str]


class Decision(Model):
    status: Literal["pending", "approved", "rejected", "send_back"] = "pending"
    comment: str = ""
    decided_at: datetime | None = None


class Usage(Model):
    provider: str
    model: str
    returned_models: list[str] = Field(default_factory=list)
    seed: int | None
    temperature: float | None
    config_hash: str
    prompt_hashes: dict[str, str]
    playbook_hashes: dict[str, str] = Field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    estimated_tokens: bool = False
    tool_calls: dict[str, int] = Field(default_factory=dict)
    blocked_tool_calls: int = 0
    external_services: list[str] = Field(default_factory=list)
    wall_seconds: float = 0
    estimated_cost_usd: float | None = None


class ApprovalPackage(Model):
    schema_version: Literal["1.0"] = "1.0"
    run_id: str
    state: Literal["AWAITING_HUMAN_DECISION"] = "AWAITING_HUMAN_DECISION"
    signal: Signal
    diagnosis: Diagnosis
    timeline: list[TimelineEvent] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    findings: list[Claim] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    recommendation: Recommendation | None = None
    decision: Decision = Field(default_factory=Decision)
    trace: str = "trace.md"
    usage: Usage
