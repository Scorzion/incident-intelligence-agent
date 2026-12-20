# Incident Intelligence Agent

A read-only advisor for the IITM FedEx SMART Center Hackathon. Give it one alert, failed job, metric anomaly, ticket, or log snippet. It reads the configured platform, checks competing explanations, and gives an engineer a cited diagnosis or a specific explanation of what evidence is missing.

## Run locally

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/getting-started/installation/), GNU Make, and Git. The first dependency installation uses the package registry. The mock, demo, and tests run offline after setup.

```sh
make setup && make demo
make test
make eval
```

The demo prints the run ID and Markdown report. Run artifacts are stored in `runs/<run_id>/`. To investigate a different synthetic case, run `.venv/bin/python -m lab.demo bad-threshold`. See the [demo walkthrough](docs/demo.md) for more cases and saved output.

## Investigate a platform signal

Use [settings.example.toml](settings.example.toml) to select local exports or read-only services. Paths to inputs are relative to the TOML file. The reporting directory defaults to `runs/` relative to the working directory. Use the same config or `AGENT_RUN_DIR` when reopening a run.

```sh
.venv/bin/agent investigate --signal signal.json --config settings.toml
printf '%s\n' 'service=worker event=job_failed' | .venv/bin/agent investigate --signal - --config settings.toml
.venv/bin/agent report RUN_ID --config settings.toml
.venv/bin/agent report RUN_ID --json --config settings.toml
.venv/bin/agent usage --config settings.toml
```

JSON accepts fields such as `kind`, `title`, `detail`, `observed_at`, and `entities`. The intake also recognizes common aliases and a one-alert envelope. The advisor stops at `AWAITING_HUMAN_DECISION`. Level 2 will add recommendations, recording approve/reject/send_back, and re-investigation.

| Output | Purpose |
| --- | --- |
| `approval_package.json`, `approval_package.md` | Triage, causal chain, confidence, evidence gaps, and pending decision |
| `artifacts/E0001.json`, … | Sanitized source records used to verify excerpts |
| `trace.jsonl`, `trace.md` | Timestamped read summaries, hypotheses, result digests, and evidence IDs |
| `usage_declaration.json`, `usage_declaration.md`, `manifest.json` | Models, budgets, observed usage, and reproducibility metadata |
| [JSON Schema](schemas/approval_package.schema.json) | Machine-readable package contract |

## Hosted and compatible providers

The hosted default is the pinned GPT-5.4 mini snapshot. Select it with environment variables, or set `[model]` in the config. Keep the API credential in the environment.

```sh
export AGENT_PROVIDER=openai-compatible
export AGENT_MODEL=gpt-5.4-mini-2026-03-17
.venv/bin/agent investigate --signal signal.json --config settings.toml
```

Set `OPENAI_API_KEY` for OpenAI or `AGENT_API_KEY` for the configured endpoint. To use a custom Chat Completions endpoint, set `AGENT_BASE_URL` to its API base, including `/v1` if required, and set `AGENT_MODEL` to a pinned model available there. Local loopback endpoints may use HTTP. Provider flags for temperature, seed, JSON mode, and token parameter names are documented in the [configuration guide](docs/configuration.md).

## Container

```sh
docker build -t incident-advisor .
docker run --rm incident-advisor --help
.venv/bin/python -m lab.generate producer-contract
docker run --rm --network none \
  --mount "type=bind,source=$PWD/lab/.generated/producer-contract,target=/inputs,readonly" \
  --mount type=volume,source=incident-advisor-runs,target=/runs incident-advisor \
  investigate --signal /inputs/signal.json --config /inputs/config.toml
```

To retain reports, mount a directory writable by container UID 10001 to `/runs`. Mount platform exports and the TOML under a read-only input directory. The [connector guide](docs/connectors.md) lists supported sources and GCP access requirements.

## Project map

- `src/incident_agent/` contains the investigation loop, gateway, evidence ledger, providers, and reporting.
- `lab/` contains synthetic sources, the CLI-based evaluator, and evaluator-only ground truth.
- `tests/` contains policy, artifact, provider, and full-run tests.
- `docs/` contains the [design](docs/design.md), [PDF](docs/design.pdf), [demo](docs/demo.md), [presentation outline](docs/slides.md), and [limitations](docs/limitations.md).
