# Incident Intelligence Agent

Level 1 design for the IITM FedEx SMART Center Hackathon.

## 1. Architecture

One signal enters the Python CLI as JSON or text. Intake masks sensitive values, normalizes the signal, and converts observation timestamps to UTC. A provider-agnostic planner proposes a short batch of reads and updates a hypothesis board. The runtime compares those hypotheses with retrieved evidence, builds an evidence-backed timeline and dependency graph, and asks the diagnosis and skeptic stages to assess the proposed cause. A validated JSON and Markdown package stops in AWAITING_HUMAN_DECISION.

The planner sees a tool catalog. The ToolGateway validates and dispatches each approved call. Connectors return records to the gateway, which routes them through masking and the evidence ledger before they reach the planner. A separate reporting layer renders the same validated package to JSON and Markdown and stores the structured investigation trace and usage declaration. The provider can be the deterministic mock, a replay cache, or a configured Chat Completions endpoint.

The package schema includes recommendation and decision fields. Phase 4 can populate remediation, risks, impact, pre/post validation, rollback, and prevention, then record a reviewer decision. A new investigation can consume reviewer comments through the same untrusted intake boundary.

## 2. Investigation and generalization

Initial independent reads compare symptoms, platform impact, run history, and lineage. Subsequent reads follow observed dependency edges, check changes before the symptom, and seek contradictory evidence. The board records priors, supporting IDs, contradicting IDs, and status. The planner stops when no useful new read remains, it repeats its proposals, or step, token, or wall-clock budgets are exhausted. The default mock searches broadly then revisits sources for retrieved upstream entities.

Connectors normalize records and access policy. Optional Markdown playbooks supply diagnostic vocabulary and candidate checks without prescribing a per-domain pipeline. BM25 search over old reports produces hypotheses only. Open-ended domain labels allow unknown failure modes. Synthetic observations and evaluator labels are outside the package and are never imported by it.

Triage requires affirmative evidence to distinguish a real failure from a false alarm. The report shows the causal mechanism, the ordered evidence for propagation, competing explanations, and the observed scope. Unavailable or conflicting evidence produces specific gaps with a suggested read source or access requirement.

## 3. Read-only and data safety

The gateway enforces a frozen connector registry, typed schemas, and operation-specific policies. SQLGlot parses the positive SQL grammar and resolves physical tables through scope analysis. The gateway permits SELECT or EXPLAIN against explicitly configured tables. SQLite snapshots open read-only. The BigQuery adapter checks native table metadata and submits only dry runs. The Git adapter constructs fixed argument lists, disables external diff/text conversion and network protocols, and reads commit objects. HTTP reads use fixed configured endpoints and GET or HEAD without redirects. Specialized cloud read RPCs use fixed verbs and routes required by their APIs. Cloud roles and short-lived credentials are provisioned separately.

Masking and instruction neutralization apply at the ingestion boundary, including signal content, logs, Git messages, and model replies. Provider context uses delimited JSON with escaped delimiter characters. Detected injection in retrieved source records is surfaced with that record's ID. The model has no shell or platform execution capability. Only the app writes its own run outputs.

Each evidence item stores its identifier, source, tool call ID, retrieval time, SHA-256 hash, masked excerpt, and relative path to the sanitized artifact. The validator checks the ID, file location, artifact hash, and literal excerpt membership. Root-cause and propagation claims require retrieved evidence and grounded wording. A separate skeptic verifies competing explanations and chronology. Citations that fail checks cause the proposed claim to be withheld or downgraded.

## 4. Confidence, evaluation, and limits

Confidence starts at 0.24. Add 0.30 for a verified direct explanation, 0.20 for independent distinct-source artifacts, 0.12 for two or more distinct observed times in the relevant sequence, and 0.08 for contradicting an alternative with independent evidence. Subtract 0.10 per material gap, up to three. Clamp to 0.05 to 0.95. Without an evidenced explanation, cap the score at 0.49. High begins at 0.80 and medium begins at 0.55. These values describe observed evidence strength for review.

The offline lab covers ten failure classes, two false alarms, and three special cases for injection, secret exposure, and missing data. The evaluator compares outcomes, domains, causal clues, confidence, and usage against separate truth files. It verifies the package and source hashes and checks the gate and safety outcomes. Live results depend on permissions and telemetry coverage. Level 1 uses bounded result samples, pattern-based masking, and short-lived access. Recent change and failure events still require evidence of a causal connection. Details of credentialed verification and adapter limits live in the limitations document.
