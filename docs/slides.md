# Level 1 presentation outline

1. **The signal**. Show one failed data-platform signal. Define what the engineer must learn before approving a change.
2. **Investigation**. Walk through intake, competing hypotheses, cross-source reads, timestamp alignment, and dependency tracing. Show the tool gateway on the read path.
3. **A diagnosis engineers can verify**. Use the demo to trace a schema change through warehouse evidence, a downstream validation failure, and workflow impact. Open two evidence artifacts.
4. **Safety and uncertainty**. Show blocked writes in tests, a neutralized injection finding, and a run that stopped inconclusive because evidence was missing.
5. **Evaluation and next level**. Show the 15-case evaluation, covering ten failure classes, two false alarms, two safety-focused cases, and one insufficient-evidence case. End on the pending human gate and the Phase 4 recommendation and review interfaces.
