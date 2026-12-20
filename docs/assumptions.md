# Assumptions

- This delivery stops after Phase 3 as specified in the working plan. The approval package contract and pending state are available in Level 1. Review actions and recommendations belong to Level 2.
- The workspace started empty. It now has a dedicated Git repository inside the pre-existing parent repository.
- Operators configure data sources and credentials before a run. A signal can identify services and times, but only trusted configuration chooses repositories, data directories, cloud projects, approved tables, and network destinations.
- Unzoned times are interpreted as UTC. The lab uses synthetic observations and a deterministic provider. Live testing requires separately provisioned read access.
- Evidence artifact pointers resolve to the verbatim sanitized connector payload within the run. Original secret-bearing bytes remain at the platform source.
