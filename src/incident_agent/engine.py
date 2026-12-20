"""Budgeted, hypothesis-driven orchestration shared by all model providers."""

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from importlib.resources import files
from pathlib import Path
from time import monotonic
from typing import Any

from pydantic import Field

from .evidence import EvidenceLedger, InvalidEvidence, digest
from .gateway import Connector, ReadResult, SearchInput, ToolGateway, within
from .models import Claim, Dependency, Hypothesis, Model, Signal, TimelineEvent, Usage
from .playbooks import load_playbooks
from .providers import ModelRequest, Provider
from .safety import canonical, sanitize
from .settings import Settings
from .trace import Trace


class RequestedRead(Model):
    tool: str = Field(min_length=1, max_length=100)
    args: dict[str, Any]
    rationale: str = Field(max_length=500)


class Plan(Model):
    requests: list[RequestedRead] = Field(max_length=4)
    hypotheses: list[Hypothesis] = Field(max_length=10)
    summary: str = Field(max_length=700)
    stop: bool = False


@dataclass
class Investigation:
    """Run state grounded in the ledger and bounded by configured budgets."""

    signal: Signal
    settings: Settings
    provider: Provider
    run_dir: Path
    connectors: list[Connector]
    signal_injection: bool = False
    start: float = field(default_factory=monotonic)
    board: list[Hypothesis] = field(default_factory=list)
    observations: list[dict[str, Any]] = field(default_factory=list)
    hints: list[Any] = field(default_factory=list)
    findings: list[Claim] = field(default_factory=list)
    dependencies: list[Dependency] = field(default_factory=list)
    timeline: list[TimelineEvent] = field(default_factory=list)
    replay: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.deadline = self.start + self.settings.budgets.max_wall_seconds
        self.ledger = EvidenceLedger(self.run_dir)
        self.trace = Trace(self.run_dir)
        self.gateway = ToolGateway(self.connectors, self.ledger)
        self.playbooks, self.playbook_hashes = load_playbooks(self.settings.playbook_dir)
        self._seen_observations: set[tuple[str, str]] = set()
        prompt_files = {
            path.name: path.read_text(encoding="utf-8")
            for path in files("incident_agent").joinpath("prompts").iterdir()
            if path.name.endswith(".md")
        }
        self.prompts = {name.split(".")[0]: text for name, text in prompt_files.items()}
        config, _ = sanitize(self.settings.model_dump(mode="json"))
        model = self.settings.model
        self.usage = Usage(
            provider=self.provider.name, model=self.provider.model,
            seed=model.seed if self.provider.name == "openai-compatible" and model.send_seed else None,
            temperature=model.temperature if self.provider.name == "openai-compatible" and model.send_temperature else None,
            config_hash=digest(canonical(config).encode()),
            prompt_hashes={stage: digest(text.encode()) for stage, text in sorted(prompt_files.items())},
            playbook_hashes=self.playbook_hashes,
        )
        if self.signal_injection:
            item, _ = self.ledger.capture("signal", "INTAKE", self.signal.model_dump(mode="json"))
            self.findings.append(Claim(text="Instruction-like content was neutralized at signal intake",
                                       evidence_ids=[item.id]))
        self.trace.step("observe", "Normalized one abnormal signal.",
                        evidence_ids=[item.id for item in self.ledger.items])

    @property
    def model_tokens(self) -> int:
        return self.usage.input_tokens + self.usage.output_tokens

    def check_with_model(self, stage: str, payload: dict) -> dict | None:
        """Invoke the selected provider and account for usage in the trace."""
        maximum = self.settings.budgets.max_model_output_tokens
        request = ModelRequest(stage, self.prompts[stage], payload, maximum)
        if (
            monotonic() >= self.deadline
            or self.model_tokens + request.input_bound + maximum > self.settings.budgets.max_tokens
        ):
            self.trace.step(stage, "Model request skipped because the remaining budget was insufficient.")
            return None
        try:
            if self.provider.service:
                self.gateway.services.add(self.provider.service)
            reply = within(self.deadline, lambda: self.provider.complete(request, self.deadline))
        except Exception:
            # Charge the full envelope on a failed request where provider usage is unknown.
            self.usage.input_tokens += request.input_bound
            self.usage.output_tokens += maximum
            self.usage.estimated_tokens = True
            self.trace.step(stage, "Model response unavailable or invalid.",
                            tokens={"input": request.input_bound, "output": maximum, "estimated": True})
            return None
        self.usage.input_tokens += reply.input_tokens
        self.usage.output_tokens += reply.output_tokens
        self.usage.cached_tokens += min(reply.cached_tokens, reply.input_tokens)
        self.usage.estimated_tokens |= reply.estimated_tokens
        if reply.returned_model and reply.returned_model not in self.usage.returned_models:
            self.usage.returned_models.append(reply.returned_model)
        if self.settings.record_replay:
            self.replay[request.key()] = reply.model_dump(mode="json")
        self.trace.step(stage, "Received a structured model response.",
                        tokens={"input": reply.input_tokens, "output": reply.output_tokens,
                                "cached": reply.cached_tokens, "estimated": reply.estimated_tokens})
        return reply.data

    def context(self, *, planning: bool = False) -> dict:
        """Build a bounded context with citation handles and a compact evidence view."""
        observations = []
        for item in self.observations[:80]:
            record = item["record"]
            compact = record if len(canonical(record)) <= 1400 else {"excerpt": item["excerpt"][:1400]}
            observations.append({**item, "record": compact, "excerpt": item["excerpt"][:230]})
        signal = self.signal.model_dump(mode="json")
        signal["detail"] = signal["detail"][:2500]
        payload = {
            "signal": signal,
            "observations": observations,
            "hypotheses": [hypothesis.model_dump(mode="json") for hypothesis in self.board],
            "dependencies": [item.model_dump(mode="json") for item in self.dependencies[:24]],
            "playbooks": [asdict(book) for book in self.playbooks[:15]],
            "hints": [canonical(hint)[:450] for hint in self.hints[:4]],
        }
        if planning:
            # Pydantic schemas remain available in each connector's public catalog.
            # The model only needs names, argument types, and descriptions here.
            payload["catalog"] = [
                {"name": item["name"], "description": item["description"],
                 "arguments": {name: prop.get("type") or prop.get("anyOf")
                               for name, prop in item["input_schema"]["properties"].items()},
                 "hint_only": item["hint_only"]}
                for item in self.gateway.catalog
            ]
            payload["calls"] = [
                {"tool": call.tool, "status": call.status, "args": call.arguments, "note": call.note}
                for call in self.gateway.calls
            ]
            payload["steps_left"] = self.settings.budgets.max_steps - len(self.gateway.calls)
        return payload


    def _add_result(self, result: ReadResult) -> None:
        if result.security_evidence:
            self.findings.append(Claim(text="Instruction-like content was neutralized at the read boundary",
                                       evidence_ids=[result.security_evidence.id]))
        if result.records and not result.evidence:
            self.hints.extend(result.records)
        for item, record in zip(result.evidence, result.records):
            fingerprint = (item.source, item.content_hash)
            if fingerprint in self._seen_observations:
                continue
            self._seen_observations.add(fingerprint)
            self.observations.append({"id": item.id, "source": item.source, "excerpt": item.excerpt,
                                      "timestamp": item.observed_at.isoformat() if item.observed_at else None,
                                      "record": record})
            if item.injection_detected:
                self.findings.append(Claim(text="Instruction-like content was neutralized in retrieved data",
                                           evidence_ids=[item.id]))
            if isinstance(record, dict):
                if item.observed_at:
                    summary = next((str(record[key]) for key in ("message", "reason", "status", "event_kind")
                                    if record.get(key)), None)
                    if summary:
                        self.timeline.append(TimelineEvent(observed_at=item.observed_at,
                            event=Claim(text=summary[:700], evidence_ids=[item.id])))
                upstream, downstream = record.get("upstream"), record.get("downstream")
                if isinstance(upstream, str) and isinstance(downstream, str) and upstream != downstream:
                    self.dependencies.append(Dependency(upstream=upstream, downstream=downstream,
                                                        evidence_ids=[item.id]))

    def gather(self) -> str:
        """Use successive complementary read plans until a documented stop condition."""
        stop = "Tool step budget reached"
        attempted: set[str] = set()
        while len(self.gateway.calls) < self.settings.budgets.max_steps:
            if not self.gateway.catalog:
                stop = "No evidence connectors are configured"
                break
            payload = self.context(planning=True)
            reply = self.check_with_model("plan", payload)
            if reply is None:
                stop = "Planner unavailable or model budget reached"
                break
            try:
                plan = Plan.model_validate(reply)
            except ValueError:
                stop = "Planner returned an invalid proposal"
                break
            valid = []
            for hypothesis in plan.hypotheses:
                try:
                    self.ledger.validate_ids(hypothesis.supporting_ids + hypothesis.contradicting_ids)
                    valid.append(hypothesis)
                except InvalidEvidence:
                    continue
            self.board = valid
            self.trace.step("investigate", plan.summary,
                            hypothesis_updates=[item.model_dump(mode="json") for item in valid])
            if plan.stop or not plan.requests:
                stop = "Planner found no further discriminating reads"
                break
            fresh = 0
            for request in plan.requests:
                if len(self.gateway.calls) >= self.settings.budgets.max_steps or monotonic() >= self.deadline:
                    break
                key = canonical([request.tool, request.args])
                if key in attempted:
                    continue
                attempted.add(key)
                fresh += 1
                result = self.gateway.call(request.tool, request.args, self.deadline)
                self._add_result(result)
                self.trace.step("read", request.rationale,
                                tool_call={"id": result.call_id, "tool": result.tool, "args": result.arguments,
                                           "status": result.status, "note": result.note,
                                           "injection_detected": result.injection_detected},
                                result_digest=result.result_digest,
                                evidence_ids=[item.id for item in result.evidence] +
                                             ([result.security_evidence.id] if result.security_evidence else []))
            if monotonic() >= self.deadline:
                stop = "Wall-clock deadline reached"
                break
            if not fresh:
                stop = "Planner repeated previously attempted reads"
                break
        self.timeline.sort(key=lambda item: (item.observed_at, item.event.evidence_ids))
        self.trace.step("investigate", "Investigation reads ended.", stop=stop)
        return stop

    def finalize_usage(self) -> Usage:
        """Complete the manifest, including measured or configured cost data."""
        self.usage.tool_calls = dict(Counter(call.tool for call in self.gateway.calls))
        self.usage.blocked_tool_calls = sum(call.status == "blocked" for call in self.gateway.calls)
        self.usage.external_services = sorted(self.gateway.services)
        self.usage.wall_seconds = round(monotonic() - self.start, 4)
        configured = self.settings.model
        if self.provider.name in {"mock", "replay"}:
            self.usage.estimated_cost_usd = 0.0
        elif configured.input_price_per_million is not None and configured.output_price_per_million is not None:
            uncached = self.usage.input_tokens - self.usage.cached_tokens
            cached_price = configured.cached_price_per_million
            if cached_price is None:
                cached_price = configured.input_price_per_million
            self.usage.estimated_cost_usd = round(
                (uncached * configured.input_price_per_million + self.usage.cached_tokens * cached_price
                 + self.usage.output_tokens * configured.output_price_per_million) / 1_000_000, 8,
            )
        return self.usage


def search_arguments(context: dict, *, entities: list[str], query: str = "") -> dict:
    """Anchor historical queries on the signal window rather than wall time."""
    timestamp = context["signal"].get("observed_at")
    since, until = None, None
    if timestamp:
        from datetime import datetime
        at = datetime.fromisoformat(timestamp)
        since, until = (at - timedelta(hours=6)).isoformat(), (at + timedelta(hours=2)).isoformat()
    return SearchInput(entities=entities[:12], query=query[:200], since=since, until=until,
                       limit=5).model_dump(mode="json")
