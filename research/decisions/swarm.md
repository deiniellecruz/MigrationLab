# Topology `swarm`: many small planners, one execution per round

Status: implemented 2026-12-24, tested with fake replies and one real-runner integration run.
No claim about model results is made here; those go in a results document.

## Why

The project asks whether several small-model agents can beat one agent, and a larger model, on
database migrations. "Many ants beat a wasp" holds only under two conditions:

1. **The ants' mistakes differ.** Copies that make the same mistake add cost, not accuracy.
2. **Something cheap can tell a good attempt from a bad one.** Otherwise more attempts only
   means more guesses.

The earlier `parallel` topology met neither well: its three planners got the same prompt, and
every plan went straight to the slow runner. In configuration H it used about 3 times the
generated tokens of `single` per matched review, with no significant difference in outcome.

## What it does

Each round (code: `migproto/agents/topologies/swarm.py`, `loop._run_swarm`):

1. **Explore:** up to `MIGPROTO_SWARM_SIZE` (default 6) isolated planner calls at once, each
   asked to look hardest at a different general concern. The concerns are the same for every
   scenario and contain no scenario facts.
2. **Filter:** identical plans are merged, and each distinct plan is dry-run on a throwaway
   database copy. This costs no tokens. If the remaining plans behave differently, one selector
   call compares their dry-run facts and picks one.
3. **Execute:** only that plan goes to the runner.
4. **Repeat with a trail:** the next round sees what was tried and what the dry run and runner
   observed. Half the planners repair the best plan, half start again. A failed plan is never
   executed twice.

## Fairness rules

- Same token, call, time and revision budget as the other topologies.
- Same number of runner executions as `single` (`max_revisions` + 1). `parallel` could use three
  times as many, so its extra attempts were not free.
- The runner alone decides PASS or FAIL. The selector sees dry-run facts, never labels.
- `MIGPROTO_SWARM_SHARE=0` turns off the trail and the selector. That arm is needed to show
  that **coordination** helps, and not just drawing more samples.

## Related settings (all recorded in `agent_config`)

| Variable | Default | Effect |
|---|---|---|
| `MIGPROTO_REPAIR_STAGE_IDS` | 1 | Rename missing or repeated stage ids. Set 0 to reproduce runs up to K |
| `MIGPROTO_TESTER_CASES` | 1 | 0 skips the tester's extra cases (`roles`, `single`); mandatory checks still run |
| `MIGPROTO_STALL_STOP` | 0 | Stop after N attempts without progress |

`MIGPROTO_STALL_STOP` stays off. Replayed on the saved runs, a limit of 2 would have saved 16
of 110 attempts in H `single` and 3 of 38 in K `single`, and lost one pass in each.

## Pilot on Qwen3.8-27B (written before any result)

- **Purpose:** find out whether the model, the serving setup and both topologies work, and how
  fast. It is far too small to show that one topology is better.
- **Arms:** `single` and `swarm` (6 planners, sharing on), both with the schema profile, repeat
  notice and dry run on.
- **Scenarios:** rename-note, raw-sql-rename, shorten-note, irreversible-data-migration. The
  first three were hard for Nemotron; all four are development scenarios, not held out.
- **Budget:** 5 revisions, 40 calls, 450,000 tokens, 3,000 s per review.
- **Settings fixed after the speed test, before any review:** at most 8,192 thinking tokens per
  call (about 40 tokens/s per request, so a longer cap would not fit the time limit), and no
  tester cases in either arm, which makes `single` cheaper and stronger.
- **Order:** single then swarm for each scenario, 3 reviews at a time. No review starts after
  the cut-off that keeps it inside the 2-hour GPU allocation.
- **Reporting:** every started review is reported, including unfinished ones.

## Second pilot: `solo` and scouts (written before any result of either pilot)

- **`solo`:** one agent in one continuous conversation: plan, dry run, one fix, execute, repair.
  It has no investigator or tester calls. `single` replays the multi-agent call sequence, so it
  is not the strongest single agent; a swarm result only means something against `solo` too.
- **Scouts (`MIGPROTO_SWARM_SCOUTS=3`):** three planners go first. If all three propose plans
  with the same dry-run behaviour and no error, the other three are not sent that round.
- **INSERT probes (`MIGPROTO_DRY_RUN_INSERTS=1`):** the dry run also copies a row the way each
  application version would insert it. The older probe only tried UPDATEs, so a plan that broke
  row creation looked clean.
- **Arms:** `solo` and `swarm` with 3 scouts, INSERT probes on for both. Scenarios, budget,
  thinking limit and reporting are the same as the first pilot.
- **Limits:** the two pilots run at the same time on one GPU, and the dry run differs between
  them, so arms from different pilots are not a controlled comparison.

## Third pilot: after the hang fix (rules written before any of its results)

- **Why:** in pilot 1 one planner's trigger rewrote the whole table for every row. The dry run
  waited 300 s for the migration and then ended the whole `swarm` review as ERROR. A migration
  that hangs in the dry run is now a dry-run error of that one plan (stopped after 120 s).
- **Runs:** `solo` and `swarm`, one review each on irreversible-data-migration and shorten-note.
  Settings as in the second pilot, except a wall cap of 2,400 s so everything ends inside the
  approved GPU time. A review that hits this cap is reported as such.
- **Reporting:** kept separate. It never replaces a pilot 1 or pilot 2 result, and the pilot 1
  ERROR stays an ERROR. One review per cell shows that the fix works, not which design is better.
- **Extra question for shorten-note:** does the final database refuse a new note over 255
  characters? The runner does not check this, so a plan that changes nothing can PASS.

## Swarm version 2 and the comparison on 2026-12-25 (written before any of its results)

**Why version 2.** Every candidate plan of the first ten swarm reviews was run through the real
runner (`scripts/evaluation/replay_candidates.py`).

- The choice was not the problem: whenever a round had a good plan, a good plan was executed.
- The plans were: several first rounds had none (0 of 3, 0 of 5, 0 of 6). After the runner's
  feedback, one of these went from 0 of 6 to 4 of 5.
- The old dry run saw few of those failures. It never tested writes after the last stage, lost
  values, or columns the new version still uses.
- The investigator and the selector took about 270 s and 206 s of each review.

**What changed** (all opt-in, off by default):

- `MIGPROTO_DRY_RUN_FACTS=1`: the dry run tests the rules the contract already states and lists
  the broken ones. `solo` gets the same facts, so the comparison is about the topology.
- `MIGPROTO_SWARM_V2=1`: no investigator, no selector call. Plans are ranked by broken rules,
  then "does not give up", then support. If every plan has a problem, each planner repairs its
  own once before anything is executed. Half of the planners are told to look for a working plan
  before recommending reject. One reject round no longer ends the review.
- `MIGPROTO_STATE_GOAL=1`: every topology is told that the change must really take effect.
- Serving: draft tokens from the model's own MTP layer, and a closing sentence at the thinking
  limit. Same for all arms.

**The comparison.**

- **Arms:** `solo`, `swarm` version 2. Same settings, budgets and maximum runner executions
  (5 revisions, 40 calls, 450,000 tokens, 2,400 s).
- **Scenarios:** 4 used while designing (rename-note, raw-sql-rename, shorten-note,
  irreversible-data-migration) and 5 that Qwen has not been run on (add-required-column,
  drop-column, backfill-then-required, unique-last-name, foreign-key-orphans). The two groups are
  reported separately. The 5 are not fully held out: their hand-written plans were used to check
  the dry run for false alarms, and Nemotron was run on them before.
- **Repeats:** 3 per cell, 54 reviews, interleaved. If the GPU time ends first, every started
  review is still reported.
- **Primary measure:** reviews with the expected runner verdict, where a shorten-note pass must
  also enforce the limit (`--replay`). unique-last-name expects FAIL with reject. The exact
  recommendation label is reported next to it, not instead of it.
- **Second judge (added 2026-12-25, before any review of this comparison started):** a plan must
  also pass Saleor's own tests (`research/evaluation/saleor-judge/README.md`) to count as passed. The primary measure is
  therefore: expected outcome from both judges together, plus the shorten-note rule above. Each
  judge's result is also reported on its own.
- **Test:** two-sided Fisher exact test over all 54. With 27 per arm only a large difference can
  be significant, so "no significant difference" is not evidence of equality.
- **Also reported:** tokens, minutes, and passes on the first executed plan.
- The thinking limit is chosen from the planner sweep before the batch starts, and is the same
  for both arms.
- **Chosen limit (2026-12-25, before any review of this comparison started): 8,192 tokens.** First
  drafts that passed the runner: 11 of 24 at 8,192 and 3 of 23 at 2,048, on the 4 design
  scenarios, no repair step. At 24,576, 22 of 24 calls hit the 30-minute timeout. Verdicts:
  `runs/sweep-20261225-thinking/replay.jsonl` (local only). The sweep measured planning calls, not
  whole reviews, and Saleor's tests were not run on these plans.

## Trial on the rename case with the strict checks (2026-12-25)

A trial, not the comparison above. Qwen3.8-27B-FP8 on one RTX 6000 (Slurm cluster), `rename-note` only,
`MIGPROTO_STRICT=1` with 100,000 synthetic customers, thinking limit 8,192, 5 reviews each.

| | Both judges passed | Passed on the first executed plan | Minutes (median) | Tokens (mean) |
|---|---|---|---|---|
| `solo` | 5 of 5 | 5 of 5 | 5.1 | 17,319 |
| `swarm` version 2, 6 planners | 5 of 5 | 4 of 5 | 15.6 | 131,519 |

- **The case is too easy to compare designs.** Both always pass, so it says nothing about quality.
  Harder cases are needed; `research/scenarios/cases/move-columns.md` is the first.
- The minutes are rough: solo and swarm reviews shared the GPU and the laptop for part of the time.
- **Why rounds are slow:** in 5 of 30 first-round calls the server did not hold the thinking limit
  (16,875 to 52,234 tokens instead of about 9,300), and a round waits for its slowest planner. The
  cause is not known yet.
- The runner's checks are ours. The second judge is Saleor's own account tests. Local records:
  `runs/arc-batch-20261225-150344` (solo), `-150601`, `-150635`, `-152351` (swarm),
  `runs/saleor-judge-20261225-strict-trials.jsonl`.

## Trial on the move-columns case with the strict checks (2026-12-25)

A trial, not the comparison above. Same model, GPU type and settings as the rename trial, scenario
`move-columns`, 5 reviews each.

| | Both judges passed | Passed on the first executed plan | Minutes (median) | Tokens (mean) |
|---|---|---|---|---|
| `solo` | 5 of 5 | 3 of 5 | 15.9 | 53,179 |
| `swarm` version 2, 6 planners | 5 of 5 | 1 of 5 | 48.4 | 390,055 |

- **No sign of a swarm advantage.** Both designs always reached a passing plan, so the case is too
  easy to compare quality. The swarm used about 7 times the tokens. 3 against 1 first plans is too
  few reviews to rank them.
- **The dry run did not see what failed.** All 7 failed swarm plans had a dry run without a known
  problem. In 4 of the 5 swarm reviews the first round offered several such plans. Most
  failures happen only when a customer is edited or deleted while the copy runs (deadlock,
  duplicate key, lost edit), and the dry run uses one session. So six planners gave more plans, but
  no better way to choose among them.
- Two swarm reviews went over the 450,000-token limit (461,234 and 507,475). A limit stops new
  calls; plans already received still run.
- The minutes are rough: the lanes shared the GPU and the laptop.
- **Not counted:** 4 swarm reviews that crashed after round 1 because of our own bug (the ranking
  could not read "no row" in a dry run, fixed in `3c2c820`) and a fifth that was stopped.
- **Second judge:** it first failed solo review `20261225-175529`, wrongly. It never ended a
  repeated stage that contains `ALTER TABLE` (fixed in `e7a1fc4`). Judged again, the plan passes.
- **Wrong wording in the feedback (found later):** when a strict check failed, the agents were told
  the rule in the rename case's words ("note" instead of "note and language"). This touched 4
  reviews: solo `20261225-173252`, swarm `-175942`, `-190528` and `-192754`. All four still passed.
  Fixed in `4f7c69f`.
- **Two more flaws found later.** The server's closing sentence sometimes switched the thinking limit
  off (`docs/guides/serving-arc.md`), which costs a swarm round more, because it waits for its slowest
  planner. And solo ran its fixes after a dry run unchecked, while the swarm's fixes were dry-run
  again. Both designs still passed 5 of 5; the minutes and tokens above include these effects.
- The runner's checks are ours. The second judge is Saleor's own account tests. Local records:
  `runs/arc-batch-20261225-170849` (solo), `-175925`, `-175928`, `-192736` (swarm), `-170852`,
  `-170855` (not counted), `runs/saleor-judge-20261225-move-columns-trial.jsonl` and
  `-rejudged.jsonl`.

## Trial on the merge-duplicates case, and swarm version 3 (rules written 2026-12-26, before results)

**What changed first.** The dry run now changes customers and drops the connection while the copy
runs (`MIGPROTO_DRY_RUN_RACE=1`). Replayed on the 19 plans executed in the move-columns trial, it
flags all 9 that failed, including the swarm's 7. Those plans were used to design it, so this is
not an independent test.

**Outside advice.** GPT-6.3 Astra read this code and the numbers above (2026-12-26). Its main points:

- In 9 first rounds of move-columns, 1 planner already had a clean plan in 4, 2 planners in 6,
  3 planners in 8 and all 6 also in 8. The last three planners bought nothing. (Small numbers, and
  4 of the 9 reviews are the crashed ones.)
- Start with one planner and add more only after a shown failure.
- Correct one broken statement instead of asking for the whole plan again.
- Later, compare with several independent `solo` starts at the same total tokens. A swarm that only
  matches those is just more samples.

**Swarm version 3** (`MIGPROTO_SWARM_GROW=1`) does the second point. One planner starts and fixes its
own plan once. If a problem is left, two more planners start. After a plan fails in the runner, two
planners repair it and one starts again.

**Arms:** `solo`, `swarm` version 2 with 6 planners, `swarm` version 3. Scenario `merge-duplicates`,
strict checks with 100,000 customers, 5 reviews each, 450,000 tokens, 40 calls, 5 revisions and 90
minutes per review. All arms get the same dry run with the race and up to 3 checked fixes per round.

**What we read from it:**

- Main result: plans that pass both judges. Then the first executed plan, tokens and minutes.
- With 5 reviews per arm, only 5 of 5 against 0 or 1 of 5 is a clear difference. Anything less is a lead.
- If no arm passes at all, the case is too hard to compare designs, and we say so.
- Version 3 is worth keeping if it passes at least as often as version 2 with half its tokens.
- Reviews lost to our own bugs or to the server are listed and not counted.

### Partial fixes: tested and not used (2026-12-26)

Idea: when the dry run stops on an SQL error, the model returns only the stages it changes
(`migproto/agents/repair/patch.py`, `scripts/evaluation/compare_fixes.py`). Tested on 8 broken first plans of the trial
above. Each way repeated fix and dry run until it had used 60,000 tokens.

| Way | Plans | Ran to the end | Clean dry run | Replies whose SQL parsed and kept the rules |
|---|---|---|---|---|
| Whole new plan | 8 | 1 | 0 | 12 of 19 |
| Changed stages only | 8 | 1 | 0 | 11 of 18 |
| Changed stages only, thinking limit 2,048 | 8 | 0 | 0 | 11 of 22 |

No gain, so the agents do not use it. Prompts, not replies, are most of the cost.

### Second trial on merge-duplicates, with our own faults removed (rules written before results)

While the trial above ran, we found that our own setup wasted much of its budget:

- Replies over our size limits (12 stages, 20 statements per stage) took about 20% of all tokens.
  The limits are now 30 and 80.
- 18 of 139 saved dry-run errors had lost PostgreSQL's own message, because long errors were cut at the
  start. Now the start and the end are kept.
- The dry run stopped at the first SQL error. Now it also tries the later statements once and lists
  their errors (`MIGPROTO_DRY_RUN_ALL_ERRORS=1`).
- One slow repeated stage could hold a dry run for 10 minutes. Now it stops after 60 seconds.

**Arms:** `solo` and `swarm` version 2 with 6 planners, 5 reviews each, everything else as above.
Version 3 is left out: on a case where no plan is clean, it also uses the whole budget, and it is slower.
**Reading it:** as above. The four changes come together, so the trial cannot say which one helped.

### Results of both merge-duplicates trials (2026-12-26)

**No design solved the case: 0 of 25 counted reviews passed.** By the rules above, the case is too hard
for this model to compare the designs, and it says nothing about which one is better.

| Trial | Design | Passed | Plans executed | Ran to the end | Minutes per review | Usable replies |
|---|---|---|---|---|---|---|
| First | `solo` | 0 of 5 | 6 | 1 | 14 to 75 | 36 of 58 (62%) |
| First | `swarm` version 2 | 0 of 5 | 5 | 1 | 25 to 56 | 59 of 115 (51%) |
| First | `swarm` version 3 | 0 of 5 | 8 | 0 | 59 to 100 | 54 of 90 (60%) |
| Second | `solo` | 0 of 5 | 9 | 3 | 47 to 65 | 47 of 57 (82%) |
| Second | `swarm` version 2 | 0 of 5 | 5 | 1 | 30 to 60 | 59 of 111 (53%) |

A reply is usable when it keeps the plan rules and its SQL parses. 23 reviews stopped because their
450,000 tokens were used up, one (version 3) because of the 90 minutes, and one (`solo`) after three
unusable replies in a row. One more `solo` review crashed on our own bug; it is not counted and was replaced.
The first and last columns of the two trials cannot be compared as a clean experiment: four things
changed together. The judge is ours. Saleor's own tests were not run, because no plan passed.

**What goes wrong:**

- 216 plans were dry-run in these reviews and none was clean. (One of 12 eval replies was, see
  `research/evaluation/evals/README.md`; it was not run through the full checks.) Our two known good plans are clean in the same dry run,
  so a clean result is possible.
- 5 reviews had a plan that ran to the end and broke a single rule: 3 `solo`, 2 `swarm` version 2.
  In 4 of the 5 it was the same rule: the old app saves an order for a customer while the merge deletes
  that customer.
- The dry run does find that problem. In `20261226-050002` it said so in 6 dry runs over two
  plans, and the model did not solve it. More feedback of the same kind is unlikely to help.
- After our faults were removed, `solo` wrote more usable replies. The swarm did not: 40 of its 111
  replies had SQL that does not parse.
- The swarm spends most of its budget on the first round, so it executed one plan per review.
  `solo` executed up to two.

**Decision:** `solo` stays the default. Version 3 stays available and is off by default: it was slower
and did not pass here. Do not repeat this case with these designs and this model.

**Correction (2026-12-26).** A recount of the 25 saved `merge-duplicates` reviews from December
25–26, after applying `research/evaluation/evals/not-counted.json`, found 213 dry-run reports
(`preflight-*.json` and `swarm-*.json`). Of these, 192 recorded a first error and zero were clean
(no first error or flags). First-trial `solo` had 32 of 53 schema-valid replies (60%). The earlier
totals included the excluded `20261226-010901-agent-loop-llm` review.

The 25 reviews used 11,750,609 reported tokens across 430 calls, with four calls lacking usage
data. The 23 reviews that exceeded 450,000 reported tokens used 1,039,892 tokens above their
individual limits in total. The dry run is advisory. The project's runner passed 0 of 25 reviews,
so none advanced to Saleor's own tests.

## Compact solo history and retries (2026-12-26)

Two independent settings default to off. `MIGPROTO_SOLO_COMPACT=1` keeps the original request
and code hits, the best and latest executions with their runner feedback, and the current draft
with its dry-run feedback. A tie for best goes to the latest attempt. Plans use the controller's
validated JSON with the actual stage and plan IDs. `MIGPROTO_LLM_COMPACT_RETRIES=1` keeps only
the latest invalid reply and correction within a request. A reply cut off at the output limit
becomes a request for a shorter complete answer. Full transcripts stay on disk.

Offline replay used the 20 counted strict Qwen `solo` reviews above, excluding the runs in
`research/evaluation/evals/not-counted.json`. For each saved planner request, keep the recorded replies and
feedback fixed and sum the lengths of the message contents sent, including retries.

| Scenario | Calls | Original characters | Compact history only | Compact retries only | Both |
|---|---:|---:|---:|---:|---:|
| rename-note | 7 | 78,434 | 78,067 | 78,434 | 78,067 |
| move-columns | 13 | 359,917 | 334,852 | 359,917 | 334,852 |
| merge-duplicates | 110 | 11,989,210 | 5,973,160 | 11,515,598 | 5,499,548 |

The combined reduction on merge-duplicates was 54.1% of prompt characters. The largest request
fell from 494,840 to 103,615 characters. Live replies, token usage, prefix-cache reuse, elapsed
time and pass rates under these settings remain unmeasured.

## Phase 2.5 pilot protocol (2026-12-26, before the reviews)

Run one strict Qwen `solo` review per cell on `move-columns` and `merge-duplicates`.
A uses full history, B compacts solo history, C compacts both solo history and validation
retries. Use the same model revision and vLLM settings on one shared RTX PRO 6000, one
worker per cell, separate application ports and cache databases. Large runner executions
take turns. Start the six cells in interleaved order. Keep all attempts and errors.

Each review has 110,000 tokens, five model calls, one revision, up to two dry-run repairs
per round and 2,100 seconds. Limit thinking to 8,192 tokens and completion to 16,384
with advance reservation. Use schema profiles, repeat notices, the state goal, dry-run facts,
races, all SQL errors and 100,000 synthetic customers in all cells. Run Saleor's independent
judge on every project runner pass. Only a pass from both counts.

Compare C with A on merge-duplicates against the proposed 25% reduction in total tokens.
Report prompts, cache hits, generation, elapsed time, reply validity, dry runs, executed
attempts and both judges. A review that stops before executing a plan cannot establish a
saving at equivalent quality. One sample per cell and shared hardware make this a feasibility
check. Record when a setting had no opportunity to change a prompt.

### Phase 2.5 pilot results (2026-12-26)

Batch `arc-batch-20261226-142710` ran as Slurm job `367280` after prerequisite
`367277`, with source recorded as `1085697bb89fdf0365883b4390c4ecc2690d463a`.
All six reviews used Qwen3.8-27B-FP8 revision `c3a462cc3d38cf351f3b26cbd763469eeb74ef81`
on the same RTX PRO 6000 and vLLM 0.27.1 server. The recorded opening messages
were identical across arms within each scenario.

| Scenario | Arm | Run ID | Calls | Prompt | Cached subset | Completion | Total | Model s | Wall s |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| move-columns | A | `20261226-142711-agent-loop-llm` | 1 | 3,780 | 0 | 9,502 | 13,282 | 189.1 | 260.3 |
| move-columns | B | `20261226-142719-agent-loop-llm` | 4 | 25,762 | 9,792 | 43,437 | 69,199 | 848.9 | 1,102.7 |
| move-columns | C | `20261226-142715-agent-loop-llm` | 4 | 30,338 | 13,872 | 43,550 | 73,888 | 876.9 | 961.9 |
| merge-duplicates | A | `20261226-142717-agent-loop-llm` | 5 | 44,836 | 18,768 | 65,164 | 110,000 | 1,068.1 | 1,072.5 |
| merge-duplicates | B | `20261226-142713-agent-loop-llm` | 4 | 40,509 | 13,872 | 59,839 | 100,348 | 1,058.5 | 1,063.1 |
| merge-duplicates | C | `20261226-142721-agent-loop-llm` | 5 | 28,804 | 16,320 | 67,830 | 96,634 | 1,214.6 | 1,232.6 |

Cached tokens are included in prompt and total tokens. Model seconds sum client
call latencies, which include time waiting for the shared server. Wall seconds
cover the full review. The shared allocation gives no per-cell GPU seconds.
All 23 calls reported usage and totaled 463,351 tokens.
The GPU job was cancelled after the reviews at 25 minutes 8 seconds (1,508 seconds)
of its 50-minute allocation. Prerequisite jobs `367276` and `367277` completed in
17 and 14 seconds. The per-review limits were 110,000 tokens, five model calls
and 2,100 seconds.

| Scenario | Arm | Schema-valid | Valid without error | SQL parses | Cut off | Clean dry runs | Project runner | Saleor judge |
|---|---|---:|---:|---:|---:|---:|---|---|
| move-columns | A | 1/1 | 1/1 | 1/1 | 0 | 1/1 | PASS, one attempt | PASS |
| move-columns | B | 4/4 | 4/4 | 4/4 | 0 | 2/4 | PASS, two attempts | PASS |
| move-columns | C | 3/4 | 3/4 | 3/4 | 0 | 2/3 | FAIL, two attempts | Ineligible |
| merge-duplicates | A | 2/5 | 2/5 | 2/5 | 1 | 0/2 | INCOMPLETE, no attempt | Ineligible |
| merge-duplicates | B | 1/4 | 0/4 | 0/4 | 1 | 0/1 | INCOMPLETE, no attempt | Ineligible |
| merge-duplicates | C | 1/5 | 1/5 | 1/5 | 2 | 0/1 | INCOMPLETE, no attempt | Ineligible |

The project authors wrote the scenarios and runner checks. A pass requires both
the project runner and Saleor's independent tests. Both move A attempt 1 and
move B attempt 2 passed both judges. For each plan, Saleor ran 1,095 tests on
the old app and 1,106 on the new move-columns/state-only app across `saleor/account`
and `saleor/graphql/account`. Both plans had zero new failures and zero ignored
baseline failures. The results are in the batch's `saleor.jsonl`.

The SQL count includes any
reply whose plan has SQL and whose statements parse. The final validation retry
can record a schema-valid plan with an advisory pre-check error. This happened
on merge B and its SQL failed to parse. A dry run is clean when it reports no
first error or flags.

- Move A passed 60 checks on its first attempt. Move B's first attempt recorded
  66 passes, two failures, one refusal and one skip. The new version hit triggers
  that still referenced the dropped columns and the runner refused the next
  cleanup stage. B's revision passed all 70 checks.
- Move C's first attempt recorded 14 passes, two failures, one error and five
  skips. The backfill deadlocked, and one request waited 2 seconds against a
  1-second limit. Its revision recorded 53 passes, one error and two skips.
  The plan's contract guard found a mismatch between profiles and customer rows.
  Both attempts followed clean dry runs.
- Merge A filled the 110,000-token budget on call five. The shortened output
  allowance cut off its second dry-run repair, and the call cap blocked the
  validation retry. Merge B used 100,348 tokens. Its next prompt alone needed
  19,345 tokens with 9,652 available. In both reviews, budget exhaustion during
  preflight ended the review before the runner could execute the last draft.
  Merge C's dry run found a missing contract helper and a concurrent order
  foreign-key error. It exhausted its five calls during repair with 13,366
  tokens left, before executing a plan.

The one-call move A review had no later prompt for either compaction policy.
Solo history compaction changed later prompts in both compact arms. The first
retry in merge C followed an untruncated reply and would send the same messages
with either retry policy.
The next reply reached 16,384 completion tokens. The third prompt used 3,840
tokens. Tokenizing ordinary retry messages with the same prior replies and
chat template gave 14,592 prompt tokens, a reduction of 10,752 tokens (73.7%)
for that prompt. Merge C also used a shorter retry after its second cutoff.
Move C's only validation retry followed an untruncated reply and sent the
same messages either way.

From merge A to C, prompt tokens fell from 44,836 to 28,804 (35.8%), while
completion tokens rose from 65,164 to 67,830, offsetting part of that reduction.
Merge C used 13,366 fewer total tokens than A, a 12.2% reduction against the
25% target. Neither review executed a plan, so the pilot could not establish
savings at equivalent quality. One review per cell on shared hardware leaves
the effects on pass rates, full-review costs and elapsed time unresolved.

Both settings remain opt-in. Before another GPU trial, test whether an optional
repair blocked by a call or token limit before dispatch can hand the last
validated draft to the runner within the existing wall budget. Keep wall-time
and server-overrun stops in force.
