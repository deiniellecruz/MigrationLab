# Decisions and experiments

Start with the [adaptive review decision and tracker](adaptive-migration-review.md). It says what is built and what has been tested.

## Agent design

| Record | About |
|---|---|
| [swarm](swarm.md) | How `solo` and `swarm` work, and the rules for comparing them |
| [single-history](single-history.md) | How single-agent history and revisions work |
| [swarm-specialists](swarm-specialists.md) | Proposal, not built |

## Experiments, in order

| Phase | Record |
|---|---|
| 3 | [Run an eligible draft when a repair cannot start](solo-repair-budget.md) |
| 4A, 4B | [Missing customer events](customer-event-probe.md), [lock ordering](move-lock-probe.md) |
| 5 | [Paired pilot of `solo`](phase5-solo-pilot.md) |
| 6 | [Repair one SQL statement](phase6-solo-sql-retry.md) |
| 7 | [Reproduce the remaining dry-run faults](phase7-fault-controls.md), and the [plan for phases 7 to 10](phase7-10-handoff.md) |
| 8 | [What the first dry-run error depended on](phase8-dry-run-diagnosis.md) |
| 9 | [One-statement retry against full-plan retry](phase9-fixed-draft-pairs.md). Not run |
