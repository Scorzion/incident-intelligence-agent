# Configuration and reproducibility

[settings.example.toml](../settings.example.toml) lists the defaults and shows how to configure data sources. Connector settings, budgets, provider endpoint, and local paths are trusted operator inputs. Incident text never changes them.

## Model providers

| Provider | Model/version | Behavior |
| --- | --- | --- |
| `mock` | `evidence-heuristic-v1` | Deterministic read planning and diagnosis. No RNG or network. |
| `replay` | Set `model.model` to the recorded model version | Returns sanitized cached completions by request hash. A cache miss reports model unavailability. |
| `openai-compatible` | `gpt-5.4-mini-2026-03-17` by default | Uses `POST /chat/completions` to generate structured text. It receives no executable tool handles. |

The OpenAI defaults use reasoning effort `none`, temperature `0`, JSON object mode, and seed `42`. The seed field is best effort and deprecated. Use `send_seed = false`, `send_temperature = false`, or `json_mode = false` for endpoints that omit those parameters. Use `max_output_field = "max_tokens"` if the endpoint uses the older parameter. The agent parses and validates JSON in both modes. [OpenAI model snapshot](https://developers.openai.com/api/docs/models/gpt-5.4-mini), [parameter support](https://developers.openai.com/api/docs/guides/latest-model/gpt-5.4), [Chat Completions API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create).

## Replay and usage

Set `record_replay = true` at the top level to save `replay.json` in the completed run. Re-run the same signal and fixture data with `provider = "replay"` and `replay_file` under `[model]`. Relative replay paths resolve against the config file. Keys incorporate the exact delimited request, versioned prompt content, stage, and requested output cap. The replay provider does not fall back to a live model.

Every run records the configured and returned model names, requested seed and temperature where applicable, sanitized configuration hash, prompt and playbook file hashes, input/output/cached tokens, tool counts, wall time, and contacted services. `agent usage` saves aggregate JSON and Markdown declarations. The mock and replay cost zero. To estimate hosted inference cost, provide `input_price_per_million`, `output_price_per_million`, and optionally `cached_price_per_million` under `[model]`. Platform service costs are outside that estimate.

Prompts live in `src/incident_agent/prompts/*.v1.md`. Change the versioned filename when changing behavior and keep one active file per stage. Review its manifest hash with the run. The default playbooks live in `src/incident_agent/playbooks/`. Set `playbook_dir` to a trusted directory of Markdown tables with Domain, Terms, Hypothesis, and Check columns. An empty directory disables playbooks. Unknown domains can use `other:<description>`.
