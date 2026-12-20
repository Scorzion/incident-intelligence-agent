# Incident domain playbook

Each row supplies diagnostic vocabulary, a competing hypothesis, and candidate evidence.
Use broad evidence first. Domains remain open-ended when no terms match.

| Domain | Terms | Hypothesis | Check |
| --- | --- | --- | --- |
| pipeline | orchestrator, scheduler, upstream task, queued, executor, heartbeat, dag run | A run dependency or scheduler prevented progress | Compare scheduler events, task state and upstream availability |
| schema | schema, contract, missing field, unknown column, field type, nullable | A producer and consumer disagree about the data contract | Compare the expected schema, actual schema, and deployment chronology |
| sql | sql, query, syntax, parser, compilation, ambiguous, transformation | A query failed to parse or evaluate | Compare the query job error, input availability, and query revision |
| gcp | google cloud, gcp, service incident, regional outage, managed service, service degradation | A managed service disruption affected the failing workload | Compare service status, regional impact, and first failure |
| iam | iam, permission, denied, identity, credential, unauthorized, authentication, access policy | Missing access prevented the workload from reading a dependency | Compare denied access events and the current or recent access policy |
| connectivity | dns, network, connectivity, resolution, handshake, connection, unreachable | The workload could not reach a dependency | Compare connection errors, DNS results, and network or routing changes |
| infrastructure | configuration, config, terraform, deployment, quota, storage capacity, infrastructure | A configuration or infrastructure change preceded the symptom | Compare audit events and configuration before and after the symptom |
| dependency | rate limit, api, quota, throttled, http 429, upstream response, timeout, dependency | An upstream API or dependency could not meet demand | Compare the upstream response, dependency health, and client retries |
| data_quality | data quality, unexpected source, null, duplicate, malformed, data validation, invalid value | Unexpected input caused a validation failure | Compare validation errors with a bounded description of the source data |
| application | exception, defect, application, runtime, framework, stack trace, crash, version | A code or framework defect caused the failure | Compare the stack trace and commit history with input and platform checks |
| security | secret exposure, sensitive logging, credential material, pii, token exposure | Application telemetry exposed sensitive information | Verify masking and compare logging behavior against policy expectations |
