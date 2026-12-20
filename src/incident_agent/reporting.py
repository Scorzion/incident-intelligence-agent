"""Render and verify durable run artifacts and usage declarations."""

from collections import Counter
from datetime import UTC, datetime
import json
from pathlib import Path
import re

from .diagnosis import diagnose
from .engine import Investigation
from .evidence import EvidenceLedger
from .models import ApprovalPackage, Claim, Usage
from .trace import markdown

_RUN_ID = re.compile(r"^[a-f0-9]{32}$")


def write_json(path: Path, value: object) -> None:
    """Write UTF-8 JSON through a temporary file within the same directory."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _claims(lines: list[str], claims: list[Claim]) -> None:
    for claim in claims:
        lines.append(f"- {markdown(claim.text)} ({', '.join(claim.evidence_ids)})")
    if not claims:
        lines.append("No verified observations for this section.")
    lines.append("")


def render_report(package: ApprovalPackage) -> str:
    """Create the human review document from its machine-readable counterpart."""
    diagnosis = package.diagnosis
    lines = [
        f"# {markdown(package.signal.title)}", "",
        f"**Run** {package.run_id}", "",
        f"**State** {package.state}", "",
        f"**Outcome** {diagnosis.outcome.value.replace('_', ' ')}", "",
        f"**Domains** {', '.join(markdown(domain) for domain in diagnosis.domains)}", "",
        f"**Severity** {diagnosis.severity}. {markdown(diagnosis.severity_rationale)}", "",
        f"**Confidence** {diagnosis.confidence.level} ({diagnosis.confidence.score:.2f}). "
        f"{markdown(diagnosis.confidence.rationale)}", "",
        "## Triage", "",
    ]
    _claims(lines, [diagnosis.triage] if diagnosis.triage else [])
    lines += ["## Root cause", ""]
    _claims(lines, [diagnosis.root_cause] if diagnosis.root_cause else [])
    lines += ["## Causal chain", ""]
    for index, claim in enumerate(diagnosis.causal_chain, 1):
        lines.append(f"{index}. {markdown(claim.text)} ({', '.join(claim.evidence_ids)})")
    if not diagnosis.causal_chain:
        lines.append("No verified causal chain.")
    lines += ["", "## Alternatives", ""]
    for hypothesis in diagnosis.alternatives:
        support = ", ".join(hypothesis.supporting_ids) or "none"
        contradict = ", ".join(hypothesis.contradicting_ids) or "none"
        lines.append(f"- {markdown(hypothesis.hypothesis)}. {hypothesis.status}. "
                     f"Supporting evidence {support}. Contradicting evidence {contradict}.")
    lines += ["", "## Observed impact", ""]
    _claims(lines, diagnosis.blast_radius)
    lines += ["## Timeline (UTC)", ""]
    for event in package.timeline:
        lines.append(f"- {event.observed_at.isoformat()} · {markdown(event.event.text)} "
                     f"({', '.join(event.event.evidence_ids)})")
    lines += ["", "## Dependencies", ""]
    for dependency in package.dependencies:
        lines.append(f"- {markdown(dependency.upstream)} → {markdown(dependency.downstream)} "
                     f"({', '.join(dependency.evidence_ids)})")
    lines += ["", "## Safety findings", ""]
    _claims(lines, package.findings)
    lines += ["## Missing evidence", ""]
    for gap in diagnosis.missing_evidence:
        lines.append(f"- {markdown(gap.needed)}. Obtain through {markdown(gap.tool_or_access)}.")
    if not diagnosis.missing_evidence:
        lines.append("No material gaps were identified for the stated conclusion.")
    lines += ["", "## Evidence index", ""]
    for item in package.evidence:
        lines.append(f"- **{item.id}** [{markdown(item.source)}]({item.raw_artifact}) · "
                     f"{item.tool_call_id} · retrieved {item.retrieved_at.isoformat()}<br>")
        lines.append(f"  {markdown(item.excerpt)}")
    lines += ["", "## Decision", "", f"**Status** {package.decision.status}", "",
              "[Investigation trace](trace.md) · [Usage declaration](usage_declaration.md)", ""]
    return "\n".join(lines)


def render_usage(data: dict, title: str = "Usage declaration") -> str:
    """Provide a Markdown rendering of the corresponding JSON usage manifest."""
    lines = [f"# {title}", ""]
    for key, value in data.items():
        if value is None:
            value = "unknown"
        label = key.replace("_", " ").capitalize()
        if isinstance(value, dict):
            lines += [f"## {label}", ""]
            lines.extend(f"- {markdown(item)} · {markdown(detail)}" for item, detail in sorted(value.items()))
            lines.append("")
        elif isinstance(value, list):
            lines.extend([f"**{label}** {', '.join(markdown(item) for item in value) or 'none'}", ""])
        else:
            lines.extend([f"**{label}** {markdown(value)}", ""])
    return "\n".join(lines)


def package_run(run: Investigation, stop: str) -> ApprovalPackage:
    """Run diagnosis and emit a validated Level 1 package for human review."""
    diagnosis = diagnose(run)
    for result in run.gateway.calls:
        if result.status in {"unavailable", "timeout"} and len(diagnosis.missing_evidence) < 16:
            from .models import MissingEvidence
            diagnosis.missing_evidence.append(MissingEvidence(
                needed=f"Observations unavailable through {result.tool}",
                tool_or_access=f"Check read access and availability for {result.tool}",
            ))
    # Operational connector failures are visible in the trace and usage. The
    # diagnosis rubric uses the material gaps identified by the evidence check.
    usage = run.finalize_usage()
    package = ApprovalPackage(
        run_id=run.run_dir.name, signal=run.signal, diagnosis=diagnosis, timeline=run.timeline,
        dependencies=run.dependencies, findings=run.findings, evidence=run.ledger.items, usage=usage,
    )
    run.ledger.validate_package(package)
    run.trace.render()
    write_json(run.run_dir / "usage_declaration.json", usage.model_dump(mode="json"))
    (run.run_dir / "usage_declaration.md").write_text(render_usage(usage.model_dump(mode="json")), encoding="utf-8")
    write_json(run.run_dir / "manifest.json", {
        "schema_version": package.schema_version, "agent_version": "0.1.0",
        "run_id": package.run_id, "completed_at": datetime.now(UTC).isoformat(),
        "stop_reason": stop, "budget": run.settings.budgets.model_dump(), "usage": usage.model_dump(mode="json"),
    })
    if run.replay:
        write_json(run.run_dir / "replay.json", run.replay)
    (run.run_dir / "approval_package.md").write_text(render_report(package), encoding="utf-8")
    write_json(run.run_dir / "approval_package.json", package.model_dump(mode="json"))
    return package


def load_report(root: Path, run_id: str) -> ApprovalPackage:
    """Open a complete run and independently revalidate its evidence."""
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError("Invalid run ID")
    run_dir = root / run_id
    if run_dir.is_symlink():
        raise ValueError("Run directory cannot be a symlink")
    package = ApprovalPackage.model_validate_json((run_dir / "approval_package.json").read_text(encoding="utf-8"))
    if package.run_id != run_id:
        raise ValueError("Run identifier does not match its directory")
    EvidenceLedger.reopen(run_dir, package.evidence).validate_package(package)
    return package


def aggregate_usage(root: Path) -> dict:
    """Aggregate completed run manifests and persist JSON and Markdown declarations."""
    root.mkdir(parents=True, exist_ok=True)
    usages = []
    for folder in sorted(root.iterdir()):
        if (folder.is_dir() and not folder.is_symlink() and _RUN_ID.fullmatch(folder.name)
            and (folder / "approval_package.json").is_file()):
            usages.append(Usage.model_validate_json((folder / "usage_declaration.json").read_text(encoding="utf-8")))
    counts: Counter = Counter()
    for usage in usages:
        counts.update(usage.tool_calls)
    costs = [run.estimated_cost_usd for run in usages]
    values = {
        "runs": len(usages),
        "models": sorted({f"{run.provider}/{run.model}" for run in usages}),
        "returned_models": sorted({model for run in usages for model in run.returned_models}),
        "input_tokens": sum(run.input_tokens for run in usages),
        "output_tokens": sum(run.output_tokens for run in usages),
        "cached_tokens": sum(run.cached_tokens for run in usages),
        "estimated_tokens": any(run.estimated_tokens for run in usages),
        "external_services": sorted({service for run in usages for service in run.external_services}),
        "seeds": sorted({run.seed for run in usages if run.seed is not None}),
        "config_hashes": sorted({run.config_hash for run in usages}),
        "prompt_hashes": sorted({f"{name}: {value}" for run in usages for name, value in run.prompt_hashes.items()}),
        "tool_calls": dict(counts),
        "blocked_tool_calls": sum(run.blocked_tool_calls for run in usages),
        "wall_seconds": round(sum(run.wall_seconds for run in usages), 4),
        "estimated_cost_usd": round(sum(cost for cost in costs if cost is not None), 8)
        if all(cost is not None for cost in costs) else None,
    }
    write_json(root / "usage_declaration.json", values)
    (root / "usage_declaration.md").write_text(render_usage(values, "Aggregate usage declaration"), encoding="utf-8")
    return values
