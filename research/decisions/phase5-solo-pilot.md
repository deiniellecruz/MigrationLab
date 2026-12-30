# Phase 5 — Paired pilot of solo recovery and diagnostic probes

Status: All eight reviews completed on 2026-12-27 (America/Los_Angeles). Independent Saleor judging is complete.

## Question and fixed design

Does the combined recovery/probe package yield more joint passes or better diagnosis than current
full-history solo within the same budget? Eight reviews are fixed in advance: two replicates of
arms A and B on each development scenario, `move-columns` and `merge-duplicates`. All share one
Qwen3.8-27B-FP8 server on a Slurm cluster with vLLM 0.27.1; record exact revision, quantization, allocation,
endpoint and serving flags from the actual serving record. No other models, training or Brev.

Both arms use full solo history and ordinary validation-retry history. A explicitly disables all
four settings below. B enables only these four differences:

- `MIGPROTO_SOLO_REPAIR_FALLBACK=1`
- `MIGPROTO_DRY_RUN_CONTRACT_WRITES=1`
- `MIGPROTO_DRY_RUN_CUSTOMER_EVENTS=1`
- `MIGPROTO_DRY_RUN_MOVE_LOCKS=1`

Every review has 110,000 total tokens, five model calls, one revision, two dry-run repairs and
2,100 seconds; 8,192 thinking tokens and 16,384 maximum completion tokens, including advance
reservation. The eight-review token ceiling is 880,000, including every repair/retry. There are no
additional Qwen generation requests, unmetered generation prerequisites or replacement reviews.
Schema profiles, repeat notices, state goal, stage-ID repair, dry-run facts/races/all-errors and
strict 100,000-row runner checks are common. At most one large runner executes at a time. External
tracing is disabled. Sampling is common and recorded; default temperature 1.0 and top-p 0.95.

Launch order is balanced in two four-review blocks, three seconds apart, workers 1–8:

| Launch | Arm | Scenario | Replicate |
|---|---|---|---|
| 1 | A | move-columns | 1 |
| 2 | B | merge-duplicates | 1 |
| 3 | B | move-columns | 1 |
| 4 | A | merge-duplicates | 1 |
| 5 | B | move-columns | 2 |
| 6 | A | merge-duplicates | 2 |
| 7 | A | move-columns | 2 |
| 8 | B | merge-duplicates | 2 |

Application ports, Redis databases and execution locks are distinct for all workers. Verify actual
local eight-worker safety, shared-template behavior and resources before launch. If prerequisites
require lower concurrency, record and approve that change before any review; do not adapt based on
review outcomes. The launch deadline must leave the allocated review budget within serving time.

## Outcomes and decision

The primary result is joint PASS per scenario: the project's strict runner and Saleor's separate
judge both pass. Run Saleor only on strict runner passes and report both outcomes. The scenarios
and runner checks are project-authored; Saleor tests do not replace data-preservation checks.
Record every attempt, including failures before a successful final attempt, and all infrastructure
errors. Preserve raw logs, plans, refused checks and exceptions without overwriting earlier files.

Secondary results: reviews reaching runner execution; INCOMPLETE separately from FAIL, refused and
error outcomes; prompt, cached-subset, completion and total tokens; model-call latency and wall time;
reply validity, dry-run results, executed attempts, fallback opportunities/use and each probe's
opportunity, result or inconclusive reason. Cached tokens remain included in prompts and totals.
A diagnostic improvement is distinct from a correct solution or efficiency improvement. Shared
server contention means latency is not per-review dedicated GPU time.

Missing run scope, usage or judge results remain unknown; do not infer a pass or impute token
savings. No discretionary review reruns, extra samples or budget changes; budgeted validation retries and
revisions remain part of the fixed controller. Failures caused by infrastructure
remain listed and are not silently replaced. No pass-rate significance or formal benefit claim
follows from two replicates on development cases or from this bundled intervention.

Keep defaults unchanged. Improved joint passes with no observed scenario regression are a signal
for a larger confirmatory experiment, not evidence to change defaults. Improved diagnosis alone
supports separate diagnostic work. Record the exact dirty-worktree source hashes, driver/settings,
connection-file hashes without keys, allocation and all raw evidence in a new ignored pilot folder.

## Pilot results, 2026-12-27

The project-authored strict runner passed 1/2 A and 2/2 B reviews on `move-columns`.
Saleor's separate judge passed all three, giving the same joint counts. Both arms had
0/2 joint passes on `merge-duplicates` because each review stopped short of a strict pass.
The package produced one additional joint move pass and let two more merge drafts
reach the runner, where both failed.

The run ID for each row is `20261227-<start>-agent-loop-llm`. Attempt numbers are local to
that run. Counts in parentheses are runner check outcomes. Saleor runs only on strict passes.
The runner records the database, step and application scope for each check in `events.jsonl`.
The six executed attempts started from `seed:dd642c8a76cd6b4b` and used old Saleor revision
`0c0e2697cc72aa999f7786ae8aeda7665bd4285f`. The recorded state-only revisions were
`fb756ba3adb4ea09211047c0704f07f2f15ead5e` for move and
`bd8e8d191fa297a8750aa25de44fdcf4cad60191` for merge.

| Launch | Arm and scenario | Start | Strict verdict | Executed attempts and terminal reason | Saleor |
|---|---|---|---|---|---|
| 1 | A move 1 | 003839 | PASS | a1 FAIL (55 pass, 3 fail, 1 refused, 1 skipped). Old delete, strict row 12 and app errors failed. Contract was refused. a2 PASS (65 pass). | PASS |
| 2 | B merge 1 | 003842 | FAIL | a1 FAIL (9 pass, 1 error, 5 skipped). Backfill SQL attempted to assign to a qualified target column `u.email`. A further repair was refused before dispatch by the token budget. | — |
| 3 | B move 1 | 003845 | PASS | a1 PASS (72 pass) after dry-run repair. | PASS |
| 4 | A merge 1 | 003848 | ERROR | No runner attempt. The controller could not parse the final JSON reply after validation retries. | — |
| 5 | B move 2 | 003851 | PASS | a1 PASS (64 pass). | PASS |
| 6 | A merge 2 | 003854 | ERROR | No runner attempt. The controller could not parse the final JSON reply after validation retries. | — |
| 7 | A move 2 | 003857 | INCOMPLETE | No runner attempt. The controller reached its five-call limit before dispatching a further dry-run repair. | — |
| 8 | B merge 2 | 003900 | FAIL | a1 FAIL (33 pass, 12 fail, 1 error, 3 skipped). Backfill hit the unique email constraint and strict rows 1–12 failed. The controller had reached its five-call limit. | — |

A reached the runner in 1/4 reviews and executed two attempts. B reached it in 4/4
and executed four attempts. The merge comparison shows more executed diagnoses in B.
Both B merge reviews exercised fallback and neither yielded a passing plan. In the two A merge reviews, the opening replies failed PostgreSQL syntax validation
near `SELECT` (launch 4) and `TRIGGER` (launch 6). Each then returned two truncated
JSON replies at the 16,384-token completion limit. Neither review had a validated draft
for fallback or a dry-run report.
The A move review at launch 7 reached the repair-budget boundary with a recorded draft and
dry-run errors. Whether that draft would have passed the strict runner is unknown.

Each of the three Saleor judge runs covered 1,095 old-version and 1,106 new-version
tests from `saleor/account` and `saleor/graphql/account`, with zero new failures and
zero ignored baseline failures. Judge times for launches 1, 3 and 5 were 197.2 s,
182.6 s and 184.2 s, respectively. The separate judge used the final executed plan
of each strict pass. Its records are in `saleor.jsonl`.

### Usage and timing

Cached tokens are a subset of prompt tokens and are included in the total. Valid proposals
are the controller's recorded count. Model time sums call latency, including validation
retries, on a shared server. Wall time is controller elapsed time per review.

| Launch | Calls | Valid proposals | Prompt | Cached | Completion | Total | Model s | Wall s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 4 | 4 | 31,816 | 15,504 | 33,845 | 65,661 | 684.2 | 922.2 |
| 2 | 4 | 2 | 42,384 | 13,056 | 56,829 | 99,213 | 1,049.4 | 1,068.0 |
| 3 | 3 | 2 | 18,918 | 7,344 | 31,426 | 50,344 | 696.6 | 833.2 |
| 4 | 3 | 0 | 28,665 | 12,240 | 45,368 | 74,033 | 879.2 | 880.9 |
| 5 | 2 | 1 | 9,148 | 4,896 | 19,544 | 28,692 | 467.0 | 563.2 |
| 6 | 3 | 0 | 26,525 | 10,608 | 44,295 | 70,820 | 906.6 | 908.2 |
| 7 | 5 | 2 | 57,131 | 28,560 | 52,869 | 110,000 | 1,045.7 | 1,064.8 |
| 8 | 5 | 1 | 48,729 | 20,400 | 61,271 | 110,000 | 1,232.2 | 1,312.8 |
| A sum | 15 | 6 | 144,137 | 66,912 | 176,377 | 320,514 | 3,515.7 | 3,776.1 |
| B sum | 14 | 6 | 119,179 | 45,696 | 169,070 | 288,249 | 3,445.2 | 3,777.2 |

All 29 responses reported usage and cached-prompt counts. Separate reasoning-token counts
were unavailable. The 608,763 total tokens include 112,608 cached prompt tokens and
fit within the fixed 880,000 cap. B used fewer tokens on move (79,036 vs 175,661)
and more on merge (209,213 vs 144,853). These comparisons include different stopping
points and cannot establish a general efficiency gain. The supervisor recorded $0.00 in
model API charges. Cluster allocation cost is unknown. Review latencies overlap, and the
batch ran from about 08:38:39 to 09:00:53 UTC.

### Dry-run results and diagnostic opportunities

The entries below follow evaluation order within each review. The flag counts include
common facts. An SQL error can stop the dry run before later probes.

| Launch | Dry runs | First errors or flags |
|---|---:|---|
| 1 | 4 | Missing `u.user_id` in backfill, then 2 foreign-key write flags, then 1 remaining delete flag, then clean revision. |
| 2 | 2 | Missing FROM entry for `x`, then invalid qualified target column `u.email`. |
| 3 | 2 | 4 flags for missed or mismatched profile writes and surviving old columns at intermediate contract boundaries, then clean repair. |
| 4 | 0 | Reply validation exhausted before a valid draft. |
| 5 | 1 | Clean. |
| 6 | 0 | Reply validation exhausted before a valid draft. |
| 7 | 2 | 4 flags related to an orphan profile from a raced deletion, then a backfill retry foreign-key error. |
| 8 | 1 | Duplicate key in `userprofile_user_email_key`. |

- **Fallback.** B used its retained drafts when a repair was refused before dispatch on
  launches 2 (tokens) and 8 (calls). Their first dry-run backfill errors matched the runner's
  subsequent failures. The B move reviews already had clean final dry runs.
- **Contract writes.** On launch 3, the new-version update succeeded at both intermediate
  contract boundaries on the first draft. The common schema facts still flagged remaining old
  columns there. Final-boundary updates succeeded on all three B move drafts. The new probe
  produced no write failure in those five observations.
- **Customer events.** Four probes ran after successful B merge SQL stages, two on each
  review. Each persisted its test event for an active nonstaff customer without duplicates.
  Failed backfills stopped the dry runs, leaving subsequent SQL stages unprobed.
- **Copy locks.** Three eligible B move dry runs observed the copy waiting for the editor's
  lock and then both participants completed. This covers the observed lock order on the
  dry-run fixture. The initial draft on launch 3 still had a missed edit and mismatched
  profile data in the common race and preservation diagnostics. Those flags cleared after
  repair.
- **Common dry run.** Launch 1 moved from an invalid backfill reference through insert
  and delete foreign-key failures to a clean revised draft. Its remaining delete defect
  on a1 also appeared in the strict runner before the clean a2. Launch 7 exposed an orphan
  after a concurrent deletion, then a backfill retry foreign-key error. Its budget ended
  before runner execution.

### Reproducibility and scope

The frozen records are under `runs/arc-batch-20261227-003839/` and each run ID above.
The batch folder contains the manifest, frozen protocol and driver, source hashes,
worktree diff and base commit `c31800108b3986eb7d9f7f23037e4856fdbfeb7e`, allocation
record, serving settings, and worker logs. Per-run records contain the attempt checks,
dry-run reports and transcripts. The driver followed the fixed launch order with eight
local workers and one large runner at a time. External tracing was disabled.

The Slurm job was `367866` (prerequisite `367862`) on a compute node with one NVIDIA RTX PRO
6000 Blackwell Max-Q Workstation Edition GPU, driver `615.71.09`. The recorded 45-minute limit ran
from 08:35:46 to 09:20:46 UTC. The dedicated tunnel had exited at follow-up and SSH access to the cluster was
unreachable after the deadline, so final Slurm accounting could not be verified.

The served alias `qwen3.8-27b` at `http://127.0.0.1:38146/v1` resolved to
`Qwen/Qwen3.8-27B-FP8@c3a462cc3d38cf351f3b26cbd763469eeb74ef81` on vLLM 0.27.1.
The server bound `127.0.0.1:8000` on the GPU node. Serving flags set max model length
131,072, max sequences 32, GPU memory utilization 0.90, the `qwen3` reasoning parser,
prefix caching, prompt-token details, language-model-only mode and MTP with five
speculative tokens. Both arms used the budgets and sampling settings above, with a
600-second request timeout and nonempty content enforcement.

Results are limited to these data, application revisions, test interleavings and
environment. Two replicates on two development cases cannot establish a general
effect or isolate the contribution of any bundled setting. The observed probes provide
no evidence that they caused the difference in passes. Keep current review defaults.
