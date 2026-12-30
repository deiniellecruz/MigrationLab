# Phase 4B — Observe one customer-edit and move-copy lock interleaving

Status: Implemented, off by default; local validation below.

Date: 2026-12-27 (America/Los_Angeles)

## Decision

Phase 3 reproduced a deadlock in move-columns C attempt 1 by restricting its backfill to one
customer. The existing dry-run race commits an edit and a deletion and interrupts the copy. It
releases the editor once the copy waits, so it does not exercise a second lock acquisition by the
editor while the copy holds another lock.

`MIGPROTO_DRY_RUN_MOVE_LOCKS=1`, together with `MIGPROTO_DRY_RUN_FACTS=1`, now opts move-columns into
one additional advisory probe before the copy stage selected by the existing `strict.copy_stage`.
This runs before the existing race opens sessions. The probe creates a second disposable clone
of the current private dry-run database. Unlike `db.create`, it never terminates source sessions:
it uses a nonblocking clone advisory lock, refuses an occupied source, and lets PostgreSQL refuse
any connection race. Failed or unavailable cloning is inconclusive. Only its own successfully
created clone is dropped.

The editor locks the first active nonstaff customer's row without changing it. A second connection
executes one pass of the selected stage's unchanged SQL in a rollback transaction, including its
installed triggers. If `pg_blocking_pids` shows the copy waiting on the editor, the editor updates
the customer's note through the installed trigger. Both participants roll back. The result records
the customer, observed blocker relationship, participant outcomes and SQLSTATEs where available.
Only SQLSTATE `40P01` together with the observed editor blocker creates a stage-qualified advisory deadlock flag. Ordinary waits, timeouts,
SQL errors and unexercised interleavings do not become deadlock flags or safety claims.

The result is attached to that stage as `move_locks`, and the setting is exported by `runner_api`,
recorded by the agent loop and retained by the evaluation reader. Actual plan execution and all
mandatory checks remain unchanged. The runner alone decides verdicts.

## Bounds and isolation

The participant phase has a 10-second deadline, a 3-second blocker-observation window, 8-second
statement and 5-second lock timeouts. The observer uses a 1-second statement timeout; cloning and
cleanup administration use 2-second statement timeouts. On deadline the supervisor cancels only
its participant PIDs while they still belong to its owned database. Cleanup terminates owned-clone
sessions server-side and attempts the drop even if termination errors, then joins worker threads
before closing their connections. A surviving worker or failed cleanup raises an error.
Explicit transaction or session-setting SQL statements are not exercised by this probe because
they can defeat rollback or timeouts; this does not alter normal plan validation. The isolated
clone also protects the main dry run from other SQL side effects. Sequence advances, if any, occur
only on the discarded clone. A cleanup failure is an error, not evidence of a successful probe.

## Local evidence

Evidence: `runs/phase4b-move-locks/` (ignored). Eleven final synthetic database cases passed in
3.84 seconds: profile-first lock cycle, benign customer-first locking, no exercised interleaving,
busy-source connection survival, setting/facts gates and lock timeout distinct from deadlock. Additional controls cover a short
watchdog deadline against a sleeping query, an unrelated `40P01` without an observed blocker,
and a silently suppressed editor UPDATE. Watchdog and timeout tests verify no clone database,
backend or named participant thread survives.
These tests author independent SQL controls and do not load saved agent plans.

The real `runner_api.dry_run` prefix checks used a 245-customer starting template and unchanged
SQL from saved move-columns C attempt 1 and B attempt 2. Each prefix intentionally stops on a
nonexistent function immediately after the selected copy stage; no complete migration verdict
is claimed. No inference, Slurm job, application server or Saleor second judge was used.

| Saved prefix | Setting off | Setting on |
|---|---|---|
| C attempt 1 | No lock result or flag | Copy waits on editor; copy receives `40P01`; advisory flag |
| B attempt 2 | No lock result or flag | SKIP LOCKED copy completes without waiting; inconclusive, not exercised |

All four preserve the intentional downstream `bounded-stop` SQL error. Files: `summary.json`,
`C-a1-{off,on}.json`, `B-a2-{off,on}.json`, `integration.py`, `focused-final.out`. Fresh final-code repeats in `final/` preserve those first
reports and include a fifth check with B attempt 2 and the existing race enabled: it remains
inconclusive without a deadlock flag, with the intentional downstream stop. These are project-authored
development controls, not Saleor regression tests. The observed cycle demonstrates that this
interleaving can deadlock; it does not establish the original run's exact timing or lock sequence.

The full serial regression suite passed all 774 tests in 358.22 seconds (exit 0), with
tracing keys unset. The move-lock setting was unset for default regression validation.
See `pytest.out`. The scripted loop also exited 0 in 52.7 seconds, with attempt 1 FAIL
followed by attempt 2 PASS: `runs/20261227-002538-agent-loop-scripted` and `scripted.out`.
These scripted sanity checks are project-authored; Saleor's second judge was not run.

## Limits and next decision

One customer, one copy stage and one pass cannot establish concurrency safety or race freedom.
A copy that skips or never reaches the selected customer is explicitly inconclusive. Successful
completion of an observed ordering applies only to that experiment. The whole copy stage runs in
one rollback transaction here; its lock lifetime can differ from the normal per-statement commits
or repeated batches. Further interleavings, cutover mismatches and other scenarios remain separate
work. Keep the setting opt-in and comparisons methodologically consistent. Live experiments require
a new approved protocol and compute authorization.
