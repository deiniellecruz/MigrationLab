# Phase 4A — Detect missing customer-created events in the dry run

Status: Implemented, off by default; local validation below.

Date: 2026-12-26 (America/Los_Angeles)

## Decision

Phase 3's recovered merge-duplicates A draft silently dropped customer-created events when a
nullable field made `NEW IS NOT NULL` false. The existing dry run inserted customers but did not
exercise their event rows. Preservation of existing rows could not reveal an attempted new event
that was never stored.

With both `MIGPROTO_DRY_RUN_FACTS=1` and `MIGPROTO_DRY_RUN_CUSTOMER_EVENTS=1`, the merge-duplicates
dry run now inserts one `account_created` event after each successful SQL stage. It selects the
first active nonstaff customer by ID whose email has no case-insensitive duplicate, supplies empty parameters and nullable order/app fields, requires
exactly one returned ID, and reads that row back to check the customer, event type, parameters and
nullable fields. SQL is guarded and the transaction is rolled back, including trigger effects.
The event sequence may advance despite rollback, as with the existing INSERT probes.

The report records a stage-qualified advisory flag for an error, suppressed insert, or missing or
changed row. It preserves that feedback if a later SQL stage fails. This does not create a runner
observation or verdict. The runner and both judges remain unchanged. Other scenarios and default
behavior are unchanged. The setting is exported by `runner_api`, recorded in the review
configuration, and retained by the offline evaluation reader.

## Local evidence

Evidence directory: `runs/phase4a-customer-events/` (ignored). No inference, Slurm job, trainer,
Saleor judge, or application server was used for the bounded control checks.

Eight synthetic database regression cases in `tests/dry_run/test_preflight.py` passed. Independent controls
cover a valid event, a BEFORE trigger that silently suppresses it, and an AFTER trigger that deletes
it despite a returned ID. They check rollback and advisory feedback before a later SQL error, with
the setting off and with facts disabled. They also verify nonstaff, nonduplicate customer selection
and refusal of a nondisposable target before connection.

The integration script used the real `runner_api.dry_run` entry point with the exact recovered A
expansion and its one-condition-corrected control. The starting template had 245 customers, not
100,000. Each plan intentionally stopped on a nonexistent function immediately after expansion;
these are bounded prefix checks, not full migration executions.

| Expansion | Setting off | Setting on |
|---|---|---|
| Original A | No event probe or event flag | Flag after `expand-helpers`: INSERT returned no row |
| Remove `AND NEW IS NOT NULL` | No event probe or event flag | Event persisted as expected; no event flag |

All four reports retain the intentional downstream `bounded-stop` error. See `summary.json`,
`original-{off,on}.json`, `corrected-{off,on}.json`, and `integration.py` in the evidence directory. Final-code repeats, preserving the earlier reports, are in `final/`.
These project-authored controls are development evidence; they establish neither a pass-rate gain
nor general event-write correctness. The full serial suite passed 761 tests in 347.24 seconds before the final two selector/guard
cases were added; all eight final event cases then passed in 1.62 seconds, and all 11 evaluation
reader tests passed. Logs are in the same directory. The scripted loop also exited 0 in
57.7 seconds: `runs/20261226-231311-agent-loop-scripted`, attempt 1 FAIL followed by attempt 2
PASS (project-authored checks; this scripted sanity check did not run Saleor's second judge).
See `scripted.out`. The event setting was unset for full-suite and scripted-loop regression
checks; focused tests and integration explicitly exercised both settings and the facts gate.

## Limits and next decision

This checks one representative active nonstaff customer without duplicates and one event shape at successful SQL boundaries.
It does not execute the ORM signup workflow, prove that all related writes work, test concurrency,
or detect lock-order problems. A missing eligible customer is reported as advisory probe failure.
The probe cannot inspect stages after a failed SQL stage. It adds one rollback transaction per
successful SQL stage only when opted in.

Keep the setting opt-in. Consider other event shapes or customers only if new evidence warrants
them. Move-columns C's lock ordering and cutover races remain separate work; no lock experiment or
localized model repair was added here. Live comparisons require a new approved protocol and compute.
