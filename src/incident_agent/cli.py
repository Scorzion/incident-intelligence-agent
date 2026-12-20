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
    return OpenAICompatible(config.endpoint, config.model, config.temperature, config.seed)


def main() -> int:
    """Run the selected advisor command."""
    parser = argparse.ArgumentParser(prog="agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema", help="Print the approval package JSON Schema")
    job = commands.add_parser("investigate", help="Investigate one abnormal signal")
    job.add_argument("--signal", required=True, help="Input file or - for stdin")
    job.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.command == "schema":
        print(json.dumps(ApprovalPackage.model_json_schema(), indent=2))
        return 0
    try:
        if args.signal == "-":
            raw = sys.stdin.read(65537)
        else:
            with Path(args.signal).open(encoding="utf-8") as source:
                raw = source.read(65537)
        signal, flagged = observe(raw)
        settings = Settings.load(args.config)
        provider = provider_for(settings)
        tools = configured_tools(settings)
        run_dir = settings.run_dir / uuid4().hex
        run_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
        investigation = Investigation(signal, settings, provider, run_dir, tools, flagged)
        stop = investigation.gather()
        investigation.trace.render()
        print(json.dumps({"run_id": run_dir.name, "stop": stop, "evidence_count": len(investigation.ledger.items)}))
        return 0
    except (OSError, ValueError):
        print("Could not start or save the investigation. Check the signal, configuration, and output access.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
