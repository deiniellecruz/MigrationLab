# Walkthrough: one review from failure to repair

This is a recorded review (run `20261227-003839`, 2026-12-27), including its failed attempt. You can [replay it](../../README.md#try-it-without-a-gpu), [run its two plans yourself](running.md#saleor), or [watch the 3-minute demo](../demo/migrationlab-demo.mp4) ([narration](../demo/README.md)).

## The problem

While a rolling deploy is under way, two versions of an app share one database. Ordinary tests miss the resulting failures because they run one version at a time. When we renamed one column in Saleor's customer table, the 110 Saleor account tests we ran all passed, and the old app still broke.

| What goes wrong | What a customer could notice | What we recorded |
|---|---|---|
| The old app asks for a column that was renamed | Pages that need their account show errors | Read, save and create all failed ([`unsafe-rename`](../../examples/unsafe-rename)) |
| A new rule blocks something the old app does | They cannot delete their account | 147 of 3,187 background requests failed ([`agent-repair-move-columns`](../../examples/agent-repair-move-columns)) |
| Old and new copies of the data drift apart | A saved change disappears | The new app did not see what the old app saved ([`scripted-sync-failure`](../../examples/scripted-sync-failure)) |
| Old columns are removed too early | Errors, and data that must be restored from a backup | The runner refuses this step ([`live-ordering-revision`](../../examples/live-ordering-revision)) |

The middle column is our reading of what each failure would mean in a live shop. We have not measured production impact.

## The review

**The change:** move `note` and `language_code` out of the customer table (`account_user`) into a new table (`account_customerprofile`). The old app knows only the old columns, and the new app knows only the new table.

**The setup:** one agent (`solo`) running Qwen3.8-27B-FP8, on a database with 100,000 added synthetic customers.

| Time | Step | Result |
|---|---|---|
| 0 s | Search the old app's code and profile the table | 57 code matches |
| 0–217 s | Model call 1: write a plan | Dry run: SQL error, a column does not exist |
| 217–465 s | Model call 2: fix it | Dry run: the SQL runs, but a foreign key blocks creating customers |
| 465–638 s | Model call 3: fix it | Dry run: the foreign key still stops the old app deleting a customer. No dry-run fixes left, so the plan goes to the runner |
| 638–711 s | **Attempt 1** on the runner | **FAIL**: the old app could not delete customers, so the runner refused to drop the old columns |
| 711–788 s | Model call 4: revise from that evidence | Dry run: no problems |
| 788–922 s | **Attempt 2** on the runner | **PASS**: all 65 checks |

![Run overview: what broke in attempt 1, with the recorded database error for each failed check](../images/ui-diagnosis.png)

The fix was to remove the foreign key from the new table:

```diff
- user_id integer PRIMARY KEY REFERENCES account_user (id)
+ user_id integer PRIMARY KEY
```

The trade-off is that the database no longer prevents a profile row without a customer. A person should review that. The review used 4 model calls and 65,661 tokens.

## Both apps on one database

A plan is tested in two places:

1. **Dry run, on a separate copy of the database.** No app is connected. It finds SQL errors and likely conflicts early, and never decides the result.
2. **Runner, on a fresh disposable database with the old app running.** The new table is created and filled in the database the old app is using, as in a real rolling deploy. Triggers keep the old columns and the new table in step.

Attempt 2, in seconds from its start on the runner (not to scale):

```text
                    7 s      8-25 s      25 s       26-50 s      50-73 s     73 s     75 s
                    create   copy        sync new   start new    rollback    stop     drop old
                    table    old rows    to old     app, test    test        old app  columns
                    |        |           |          |            |           |        |
Old app   ===================================================================X
New table           [created, then filled and kept in sync ==================================>
New app                                             [starts ====  stop/start ================>
```

- **The old app's code was not changed.** It handled 3,053 background reads and writes before it was retired. None failed.
- **The new app joined it** and handled 434 background requests. While both ran, the runner checked that each version could read what the other wrote, created or deleted.
- **No tracked write was lost**, out of 10,184 customers that the background requests could change, even though the copy was cut off once on purpose and run again.
- **The old columns were dropped only after the old app had stopped.**

![Architecture: an agent proposes a staged plan; a dry run on a separate database copy gives advice; the runner executes the plan with the old and new app on one shared throwaway database and decides; failed checks return to the agent; passing plans go to Saleor's own tests; every attempt is recorded](../images/architecture-current.svg)

## What this shows, and what it doesn't

- **Both judges passed the final plan.** This project wrote the runner's checks. Saleor's own account tests, a separate judge, had no new failures (1,095 tests for the old version, 1,106 for the new).
- **The plans gave the same verdicts again.** We ran both on 2026-12-27. The first failed the same four checks, and the second passed all 67. The command adds two checks that the recorded review did not run.
- **It is one review, not a pass rate.** The second review with the same scenario and settings used up its model calls before it reached the runner.
- **Reliability varies with the budget.** Across two later pilots, limited to 5 model calls and 110,000 tokens per review and with varying settings, `solo` passed 5 of 7 move-columns reviews. None of their 7 merge-duplicates reviews passed.
- **Some passes are incomplete.** Without the strict checks, the runner can accept a plan that leaves the old column in place, or a shortened column that does not enforce its new limit.

All reviews from this batch are in the [Phase 5 pilot](../../research/decisions/phase5-solo-pilot.md). Other Qwen results are in the [design trials](../../research/decisions/swarm.md) and the [first pilots](../../research/results/results-qwen-pilots.md), which used weaker checks.

## Data and provenance

| Data | Provenance |
|---|---|
| Customer rows (245 in `account_user`) | **Synthetic only.** 200 customers from [`seed.py`](../../migproto/apps/saleor/seed.py) (deterministic, `random.Random(42)`), plus Saleor's `populatedb` sample data and its local superuser. No real personal data. Each run records a snapshot hash (`seed:61e4e7a7f3caa544`) |
| Added customers | **Synthetic only.** The strict checks add 100,000 by default ([`traffic.py`](../../migproto/runner/traffic.py)) |
| Optional Olist seed | `baseline --seed-source olist` uses review comments from the public Kaggle "Brazilian E-Commerce Public Dataset by Olist" as note text. The user downloads it; it is not committed. No reported result uses it |
| Saleor | Pinned at `0c0e2697`. The old and new versions for each scenario come from [`research/scenarios/patches/`](../../research/scenarios/patches) |
| Saleor scenarios (16) | Written for this project in [`scenarios.py`](../../migproto/definitions/scenarios.py). Every schema change was **introduced on purpose**; none is an upstream Saleor bug |
| Expected outcomes and scripted plans | Written by hand in `research/scenarios/proposals/`. Labels are used only for scoring, and both are hidden from evaluated agents |
| Recorded examples | Sanitized exports of real runs, described in [`examples/`](../../examples/README.md) |
| Published dataset | A historical snapshot of the Nemotron work: 14 scenarios and 226 reviews, failures included. See its [datasheet](../../research/snapshots/dataset/README.md) |
| Model in this review | `Qwen/Qwen3.8-27B-FP8` @ `c3a462cc3d38cf351f3b26cbd763469eeb74ef81`, 27.8B parameters, on vLLM 0.27.1. See the [model inventory](../../research/results/model-inventory.md) |
