"""Generate the demo and investigate it using the public CLI."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from .generate import generate, ROOT
from .scenarios import CASES


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", nargs="?", default="producer-contract", choices=sorted(CASES))
    parser.add_argument("--run-dir", type=Path)
    args = parser.parse_args()
    signal, config = generate(args.case, ROOT / ".generated" / args.case)
    if args.run_dir:
        config.write_text(f"run_dir = {json.dumps(str(args.run_dir.resolve()))}\n" + config.read_text())
    cli = [sys.executable, "-m", "incident_agent.cli"]
    studied = subprocess.run(
        [*cli, "investigate", "--signal", str(signal), "--config", str(config)],
        check=True, capture_output=True, text=True,
    )
    print(studied.stdout.strip(), flush=True)
    run_id = json.loads(studied.stdout)["run_id"]
    report = subprocess.run([*cli, "report", run_id, "--config", str(config)], check=False)
    if studied.stderr:
        print(studied.stderr, file=sys.stderr)
    return report.returncode


if __name__ == "__main__":
    raise SystemExit(main())
