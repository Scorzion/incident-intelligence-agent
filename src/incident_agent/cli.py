"""Incident Intelligence command-line entry point."""

import argparse
import json

from .models import ApprovalPackage


def main() -> int:
    """Run the selected advisor command."""
    parser = argparse.ArgumentParser(prog="agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema", help="Print the approval package JSON Schema")
    parser.parse_args()
    print(json.dumps(ApprovalPackage.model_json_schema(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
