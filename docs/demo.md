# Live demo

Run `make setup && make demo` from the repository root. After setup the demo runs offline and prints the run ID and report.

1. Show the generated signal in `lab/.generated/producer-contract/signal.json`. It contains one alert and related services.
2. Read the root cause in the report. Follow the cited warehouse record, downstream log, and pipeline event to their evidence artifacts.
3. Open `trace.md` and show that the planner inspected logs, metrics, pipeline history, lineage, and changes before diagnosis.
4. Show the pending human gate, evidence gaps if any, and token and tool usage.
5. Run `.venv/bin/python -m lab.demo injected-event` and show the findings for hostile log and Git content. Run `.venv/bin/python -m lab.demo missing-observations` to show an explicit inconclusive result.
6. Run `.venv/bin/python -m lab.demo bad-threshold` to show a false alarm with an independent health check. Run `make eval` to score the complete set.

## Saved example

The [sample report](../lab/sample_run/approval_package.md) shows the diagnosed schema change and how it propagated. Follow links to the [machine-readable package](../lab/sample_run/approval_package.json), [investigation trace](../lab/sample_run/trace.md), and [usage declaration](../lab/sample_run/usage_declaration.md). The artifact folder contains the sanitized fixture records used for the citations.

To re-render and verify a new run, pass its ID to `.venv/bin/agent report RUN_ID`. `.venv/bin/agent usage` writes aggregate usage at the root of the configured run store.
