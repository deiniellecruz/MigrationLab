# Phase 3 — Execute an eligible solo draft when an optional repair cannot start

Status: Implemented, off by default. Results are in the last section.

Date: 2026-12-26

Owner: Sol handles implementation and test execution. The lead agent reviews
the design and evidence.

Can solo keep an eligible draft when an optional repair cannot start under the
existing limits? In Phase 2.5 batch `arc-batch-20261226-142710`, the three
merge-duplicates reviews reported 306,982 tokens and ended INCOMPLETE before
executing a plan. Recovery means handing an eligible draft to the runner.
Correctness requires the resulting plan to pass both judges. Phase 3 starts
locally with zero new inference. Both compaction settings remain opt-in.
[Phase 2.5 protocol](swarm.md#phase-25-pilot-protocol-2026-12-26-before-the-reviews)
and [results](swarm.md#phase-25-pilot-results-2026-12-26).

## 1. Freeze and reproduce the pilot stops

Before changing behavior, replay the recorded responses with a fake client and
controlled budget inputs. Verify each original stop and zero runner calls.
Preserve source files, record file hashes, validation settings, original and
controller plan IDs, and validation failures. Keep held-out cases and judge
results out of the client fixtures and prompts.

| Arm and original run | Last draft in `agents/` | Original stop | Predicted recovery |
|---|---|---|---|
| A `20261226-142717-agent-loop-llm` | `planner-1-preflight.json` | A cut-off repair used the rest of the 110,000-token budget on call five. The call cap blocked validation retry. | Latest valid draft reaches runner once. |
| B `20261226-142713-agent-loop-llm` | `planner-1.json` | A retry needed 19,345 prompt tokens with 9,652 remaining. | Invalid SQL negative control. Zero runner calls. |
| C `20261226-142721-agent-loop-llm` | `planner-1.json` | The five-call cap blocked another validation retry with 13,366 tokens remaining. | The eligible opening draft reaches runner once. |

## 2. Recover inside the optional repair loop

Handle a typed pre-dispatch refusal for the call or token limit only inside
solo's optional dry-run repair loop, including validation retries within that
repair. Retain the latest completed draft in the current round that passes
hard validation, SQL parsing and the advisory prechecks. A dirty dry run
remains advisory. Existing validation and SQL guards still apply.

If there is an eligible draft and time remains, submit it once through
`runner_api.execute_plan` with the existing checks and retirement gate. Record
the refusal reason, remaining budget and retained plan ID, with links to the
draft and its dry run. Preserve provenance. Make no further model calls after
falling back to the retained draft.
Keep existing behavior for wall timeout, server overrun, transport failure,
an invalid initial response and absence of an eligible draft. Preserve earlier
attempts in the result and never reuse them as recovery drafts.

Add mocked coverage in `tests/agents/topologies/test_solo.py` for the three pilot paths,
one execution at most, no eligible draft, and recovery after an earlier
attempt. Cover refusal classification and unchanged hard stops in
`tests/agents/client/test_budget_and_request.py` and `tests/agents/client/test_llm.py`.
Run `uv run pytest` and `uv run migproto agent-loop --proposals scripted` before
merging.

## 3. Verify locally

Use the mocked replay to check controller behavior. With approval for the
local database work, replay up to two validated drafts through the isolated
`migproto staged` entry point. Export each through `facts.runner_plan` and use the pilot's
strict row count and the runner's default seed, which solo did not override.

```bash
uv run migproto staged --plan DRAFT.json --scenario merge-duplicates \
  --tests '' --strict --rows 100000 --seed 0 --provenance replay
```

Record any divergence from the original setup. Use new run IDs and compare
with the recorded baseline. Preserve every failure, error and refusal. Run
Saleor tests only for project runner passes. Record the two results
separately and count a PASS only when both pass.

The recovery gate requires exactly one runner invocation each for A and C,
zero for B, no extra inference or overages, and no regression in existing
behavior. A runner failure can establish recovery. These replays cannot
establish an improved pass rate.

## Next decision

Use move-columns B attempt 1 to design a deterministic probe for stale
triggers after columns are dropped. Use B attempt 2 as the good control if
the relevant setup is comparable. Verify the probe on both controls before
another live trial. Investigate C's deadlock and contract mismatch separately.
Consider localized stage repair after replay evidence supports it. Defer
specialists, training, GPU spending and new benchmarks.

## Results (2026-12-26)

No Qwen calls, no Slurm jobs and no Saleor judge runs. Evidence is in
`runs/phase3-repair-budget-VJHlIdnB/` (local). The replayed controller files have the same hashes
as the committed ones.

**Recovery works.** The replay reproduced all 14 recorded requests and their token counts. The runner
was mocked, so this shows only what the controller does.

| Arm | Tokens | Setting off | Setting on |
|---|---:|---|---|
| A | 110,000 | INCOMPLETE, 0 runner calls | the repaired draft reaches the runner once |
| B | 100,348 | INCOMPLETE, 0 runner calls | INCOMPLETE, 0 runner calls: its SQL does not parse |
| C | 96,634 | INCOMPLETE, 0 runner calls | the opening draft reaches the runner once |

**The recovered plans are wrong.** Both failed the project's strict runner on 100,000 synthetic
customers, so neither went to Saleor's tests. Recovery turned two INCOMPLETE reviews into two known
failures. It did not produce a pass.

| Arm | Run | Why it failed |
|---|---|---|
| A | `20261226-151407-staged` | The backfill was cut off on purpose and its rerun hit the 60 s limit. All 160 failed requests were customer creations in the old app (below). |
| C | `20261226-151540-staged` | The first stage merges customers and hit the 60 s limit. It blocked a commit for 40 s; the limit is 1 s. |

A's 160 errors come from the plan, not from the runner. Its trigger handles a new row only if
`NEW IS NOT NULL`, which PostgreSQL makes true only when every column has a value. An event with an
empty column gets `RETURN NULL`, so PostgreSQL drops it without an error. The old app then crashes on
the missing result, always in `customer_account_created_event`. With that condition removed, the
same insert succeeds on a throwaway database.

**The stale-trigger check works on both controls.** With `MIGPROTO_DRY_RUN_CONTRACT_WRITES=1` the dry
run flags move-columns B attempt 1 (`record "new" has no field "note"`) and stays clean on B attempt
2, which passed. With the setting off, both look clean. One bad and one good plan is a small sample,
and the check was designed on the bad one.

**Move-columns C.** Two small database tests show how its failures can happen. The original timing is
unknown.

- Deadlock: an app edit holds the customer row while the backfill writes the profile first, and the
  plan's trigger then updates the same customer. Each waits for the other.
- Mismatch at the cutover: an app write that lands between the final copy and the final check makes
  the plan's own check fail.

**Tests.** All 755 pass, and so does the scripted agent loop. In a run split into parallel parts,
`test_the_profile_describes_both_columns` lost its connection once and passed when its group ran
alone: `db.create` closes every connection to the template it clones, and that test reads the template.
Reviews running side by side read it the same way, so the same error is possible there.

**Open.** Whether recovery helps the pass rate needs new reviews with and without the setting. The dry
run does not look for triggers that drop inserts, as in arm A, or for lock order, as in move-columns C.
