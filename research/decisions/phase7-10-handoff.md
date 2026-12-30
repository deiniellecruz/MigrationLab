# Proposed plan for phases 7–10

Start from local checkpoint `8dd0c6a` with Phase 5 results at `16ecdac` and
its frozen protocol at `c318001`. Read `AGENTS.md` and
`migproto/agents/AGENTS.md`. The worktree contains user edits, including in
the controller and runner. Check `git status --short` and preserve them.
Use saved artifacts and small local checks first. Stop at each phase gate and
keep defaults unchanged. This handoff authorizes no new runs.

## What we know

Phase 5 tested two solo reviews per arm on each development scenario
(`runs/arc-batch-20261227-003839`). On move-columns, the project-authored
strict runner passed 1/2 in baseline A and 2/2 in B. Saleor's separate judge
passed all three strict passes, so the joint counts were the same. On
merge-duplicates, both arms were 0/2 joint passes. Saleor's judge did not
run for merge because none passed strict. This tiny bundled comparison
cannot establish a pass-rate effect. See [Phase 5](phase5-solo-pilot.md).

Phase 6 added opt-in `MIGPROTO_SOLO_SQL_RETRY=1`. An eligible solo draft can
use one existing validation retry to replace one SQL entry. The full plan
goes through validation again. Two hand-supplied repairs passed validation
and reached local preflight. Both stopped on further SQL errors. The replay
used no live inference and neither judge assessed those drafts.
See [Phase 6](phase6-solo-sql-retry.md).

Illustrative before and after for a controller-selected entry, with an
abbreviated trigger name and function. A real reply contains only the JSON
fragment. Review when the trigger must exist and verify explicit cleanup
before accepting any lifetime change. Never remove the modifier automatically.

```sql
CREATE TEMP TRIGGER example BEFORE INSERT ON account_user
FOR EACH ROW EXECUTE FUNCTION check_customer();
```

```json
{"sql":"CREATE TRIGGER example BEFORE INSERT ON account_user FOR EACH ROW EXECUTE FUNCTION check_customer();"}
```

## Phase 7 — Reproduce the remaining faults offline

Use `runs/phase6-offline-counterfactual-leab6r9_` as input and
`runs/phase6-local-dry-runs-oxf3qskl` as prior evidence. With approval for local
database work, use the existing `migproto/dry_run/preflight.py` path on isolated
245-customer clones. Reproduce the missing `public.zz_merge_target` relation
and the duplicate email from lowercasing. Separate each first error from
potential `ALL_ERRORS` cascades. Verify a minimal failing control and a good
control for each. Record why saved drafts qualify or fail eligibility and
check the guard cases in `tests/agents/repair/test_solo_sql_retry.py`. Stop if a
failure or good control cannot be reproduced.

## Phase 8 — Improve advisory feedback

Implement only a signal backed by those controls, such as dependency
readiness or duplicate-key preconditions supported by observations in
`migproto/agents/prompts/facts.py` and actual runtime diagnostics. Make it opt-in.
Report the failing condition and leave the repair to the planner. Keep
reference answers and second-judge results out of prompts. Verify the
controls and preserve mandatory data, foreign-key and retirement checks.
For controller changes, run `uv run pytest` and
`uv run migproto agent-loop --proposals scripted` before merging.

## Phase 9 — Measure one live change

Preregister a small paired development trial using known eligible frozen
drafts. Compare ordinary full-plan retry with `MIGPROTO_SOLO_SQL_RETRY=1`.
Hold model, context, budgets and every other setting fixed. Record validity,
runner execution, both judges, calls, tokens and wall time. Require explicit
user approval before any GPU work. Verify allocation and launcher policy
against `docs/guides/serving-arc.md` and current cluster documentation. Request the
allocation with `sbatch` and launch with `prun` inside it. Never use
`srun` or Brev. Stop after the
preregistered pairs and report all outcomes.

## Phase 10 — Decide whether to generalize

Run an approved held-out comparison only if Phase 9 meets its preregistered
acceptance criteria. Keep held-out cases and answers out of development.
Consider specialists or fine-tuning only if the held-out results justify
their added cost. Otherwise keep solo as the default and record the no-go.
