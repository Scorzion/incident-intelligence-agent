"""Structured trace with masked action summaries and a GitHub-readable view."""

from datetime import UTC, datetime
import html
import json
from pathlib import Path
from typing import Any

from .safety import sanitize


def markdown(value: object) -> str:
    """Escape untrusted text for a Markdown report."""
    text = html.escape(str(value), quote=False)
    for symbol in ("\\", "`", "*", "_", "[", "]", "|", "#", "!", "~"):
        text = text.replace(symbol, "\\" + symbol)
    return text.replace("\r", "").replace("\n", "<br>")


class Trace:
    """Append action metadata and render it without exposing raw tool results."""

    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        self.steps: list[dict[str, Any]] = []

    def step(self, stage: str, summary: str, **detail: Any) -> None:
        """Record a timestamped summary, evidence IDs, and budget accounting."""
        data, _ = sanitize({"timestamp": datetime.now(UTC).isoformat(), "stage": stage,
                            "thought_summary": summary, **detail})
        self.steps.append(data)
        with (self.run_dir / "trace.jsonl").open("a", encoding="utf-8") as trace_file:
            trace_file.write(json.dumps(data, ensure_ascii=False) + "\n")

    def render(self) -> None:
        """Render the structured trace as Markdown."""
        lines = ["# Investigation trace", ""]
        for step in self.steps:
            header = f"## {markdown(step['stage'])} · {step['timestamp']}"
            lines.extend([header, "", markdown(step["thought_summary"]), ""])
            for key in ("tool_call", "result_digest", "evidence_ids", "hypothesis_updates", "tokens", "stop"):
                if step.get(key):
                    lines.append(f"- **{key.replace('_', ' ')}** {markdown(json.dumps(step[key], ensure_ascii=False))}")
            lines.append("")
        (self.run_dir / "trace.md").write_text("\n".join(lines), encoding="utf-8")
