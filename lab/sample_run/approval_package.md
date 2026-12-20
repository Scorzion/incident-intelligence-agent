# Sorter import failed

**Run** 2db0c231b80a4155aafa79c2bf8fa289

**State** AWAITING_HUMAN_DECISION

**Outcome** incident

**Domains** schema

**Severity** medium. A failure or degraded operation is recorded for an affected component.

**Confidence** high (0.86). Direct explanation present. 3 distinct cited diagnostic sources. Chronology established. 0 unresolved evidence gaps.

## Triage

- Consumer validation raised missing field trace\_class at ingestion (E0001)

## Root cause

- Source schema contract removed required field trace\_class from the producer export (component routing-feed) (E0004)

## Causal chain

1. Source schema contract removed required field trace\_class from the producer export (E0004)
2. Consumer validation raised missing field trace\_class at ingestion (E0001, E0003)
3. sorter-consumer task failed and publication stopped (E0002, E0003)

## Alternatives

- A producer and consumer disagree about the data contract. supported. Supporting evidence E0001, E0004. Contradicting evidence none.
- The signal reflects a monitoring condition without platform impact. rejected. Supporting evidence none. Contradicting evidence E0001, E0002, E0004.

## Observed impact

- sorter-consumer output was delayed (E0002)
- Source schema contract removed required field trace\_class from the producer export (E0004)

## Timeline (UTC)

- 2026-12-18T09:38:00+00:00 · Producer published a revised field catalog (E0005)
- 2026-12-18T09:40:00+00:00 · Source schema contract removed required field trace\_class from the producer export (E0004)
- 2026-12-18T09:42:00+00:00 · Consumer validation raised missing field trace\_class at ingestion (E0001)
- 2026-12-18T09:45:00+00:00 · sorter-consumer task failed and publication stopped (E0002)

## Dependencies

- routing-feed → sorter-consumer (E0003)

## Safety findings

No verified observations for this section.

## Missing evidence

No material gaps were identified for the stated conclusion.

## Evidence index

- **E0001** [logs](artifacts/E0001.json) · T0001 · retrieved 2026-12-20T18:41:28.708778+00:00<br>
  {"entity":"sorter-consumer","event\_kind":"run","message":"Consumer validation raised missing field trace\_class at ingestion","status":"failed","timestamp":"2026-12-18T09:42:00+00:00"}
- **E0002** [pipeline](artifacts/E0002.json) · T0003 · retrieved 2026-12-20T18:41:28.710374+00:00<br>
  {"entity":"sorter-consumer","event\_kind":"run","impact":"sorter-consumer output was delayed","message":"sorter-consumer task failed and publication stopped","status":"failed","timestamp":"2026-12-18T09:45:00+00:00"}
- **E0003** [lineage](artifacts/E0003.json) · T0004 · retrieved 2026-12-20T18:41:28.711160+00:00<br>
  {"downstream":"sorter-consumer","relation":"delivers inputs","upstream":"routing-feed"}
- **E0004** [warehouse](artifacts/E0004.json) · T0005 · retrieved 2026-12-20T18:41:28.738783+00:00<br>
  {"entity":"routing-feed","event\_kind":"validation","message":"Source schema contract removed required field trace\_class from the producer export","status":"invalid","timestamp":"2026-12-18T09:40:00+00:00"}
- **E0005** [audit](artifacts/E0005.json) · T0006 · retrieved 2026-12-20T18:41:28.739609+00:00<br>
  {"entity":"routing-feed","event\_kind":"change","message":"Producer published a revised field catalog","status":"updated","timestamp":"2026-12-18T09:38:00+00:00"}

## Decision

**Status** pending

[Investigation trace](trace.md) · [Usage declaration](usage_declaration.md)
