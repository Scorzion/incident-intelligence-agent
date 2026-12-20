"""Incident Intelligence command-line entry point."""

import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

from .connectors import configured_tools
from .engine import Investigation
from .intake import observe
from .mock import respond
from .models import ApprovalPackage
from .reporting import aggregate_usage, load_report, package_run, render_report
from .providers import MockProvider, OpenAICompatible, Provider, ReplayProvider
from .settings import Settings


def provider_for(settings: Settings) -> Provider:
    """Build the configured provider without handing it connector handles."""
    config = settings.model
    if config.provider == "mock":
        return MockProvider(respond)
    if config.provider == "replay":
        if not config.replay_file:
            raise ValueError("Replay provider requires model.replay_file")
        return ReplayProvider(config.replay_file, config.model)

    effort = config.reasoning_effort
    if effort is None and config.model.startswith("gpt-5.4"):
        effort = "none"
    return OpenAICompatible(
        config.endpoint, config.model,
        config.temperature if config.send_temperature else None,
        config.seed if config.send_seed else None,
        json_mode=config.json_mode, max_output_field=config.max_output_field, reasoning_effort=effort,
    )


def main() -> int:
    """Run the selected advisor command."""
    parser = argparse.ArgumentParser(prog="agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema", help="Print the approval package JSON Schema")
    job = commands.add_parser("investigate", help="Investigate one abnormal signal")
    job.add_argument("--signal", required=True, help="Input file or - for stdin")
    job.add_argument("--config", type=Path)
    report = commands.add_parser("report", help="Verify and render one recorded run")
    report.add_argument("run_id")
    report.add_argument("--config", type=Path)
    report.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    usage = commands.add_parser("usage", help="Aggregate usage declarations for completed runs")
    usage.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.command == "schema":
        print(json.dumps(ApprovalPackage.model_json_schema(), indent=2))
        return 0
    try:
        settings = Settings.load(args.config)
        if args.command == "report":
            package = load_report(settings.run_dir, args.run_id)
            print(package.model_dump_json(indent=2) if args.json else render_report(package))
            return 0
        if args.command == "usage":
            print(json.dumps(aggregate_usage(settings.run_dir), indent=2))
            return 0
        if args.signal == "-":
            raw = sys.stdin.read(65537)
        else:
            with Path(args.signal).open(encoding="utf-8") as source:
                raw = source.read(65537)
        signal, flagged = observe(raw)
        provider = provider_for(settings)
        tools = configured_tools(settings)
        run_dir = settings.run_dir / uuid4().hex
        run_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
        investigation = Investigation(signal, settings, provider, run_dir, tools, flagged)
        stop = investigation.gather()

        package = package_run(investigation, stop)
        print(json.dumps({"run_id": run_dir.name, "outcome": package.diagnosis.outcome.value,
                          "state": package.state, "report": str(run_dir / "approval_package.md")}))
        return 0
    except (OSError, ValueError):
        print("Command failed. Check the signal, configuration, run evidence integrity, and file access.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
