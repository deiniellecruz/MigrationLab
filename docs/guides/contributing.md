# Ways to contribute

Start with a recorded review, or contribute CPU tests, profiling, documentation or accessibility work. These tasks need no model, GPU or paid service.

Read the [contribution rules](../../CONTRIBUTING.md) first. To help with the next goal, supporting any database and any client application, start with the [roadmap](../roadmap.md).

## Start without installing anything

1. Read the [walkthrough](walkthrough.md) of a recorded review that failed and was then repaired.
2. Open its [event log](../../examples/agent-repair-move-columns/events.jsonl) and find a check with `"status": "FAIL"` in attempt 1.
3. Write two or three sentences on what broke, which app version was affected and which fields show it. Note anything the walkthrough left unclear.

A useful note names the check and lets another reader reach the same conclusion from the file.

## Research hypotheses

Can agents use execution feedback to repair hard migrations on a small inference budget? Start with `solo`, one agent that plans and revises in a single conversation. Compare it with the same agent bringing in a specialist for an unresolved question, with both agents' costs counted against the same budget. Other comparisons can test on-demand context, different repair scopes, several agents, or a strong single model. Small-model systems may total at most 33B parameters across all models. A comparison with a strong model remains open.

Saleor's merge-duplicates task merges duplicate customers while old and new app versions share the database. In two Qwen trials, [0 of 25 counted reviews passed](../../research/decisions/swarm.md#results-of-both-merge-duplicates-trials-2026-12-26). A pass needs both our project-authored runner and [Saleor's independent tests](../../research/evaluation/saleor-judge/README.md), which were not run because no plan passed the runner. The cause is still unknown.

| Hypothesis | Comparison or diagnostic | Supporting evidence |
|---|---|---|
| Agents lack migration rules | Compare reviews with and without a general rules sheet | Fewer rule violations and more plans that pass both judges |
| Agents lack schema or app context | Compare fixed context with on-demand, read-only facts | More correct repairs after relevant lookups |
| Agents plan stages poorly | Compare reviews with and without a required stage outline before SQL | Fewer ordering failures |
| Repair scope is poorly matched | Repair the same draft by statement, stage or full plan | More repairs without new failures ([one early test](../../research/decisions/swarm.md#partial-fixes-tested-and-not-used-2026-12-26) showed no gain) |
| The evaluator misjudges plans | Run known-good and known-bad plans through both judges | Either judge rejects a good plan, or both accept a bad plan |
| Model capability is the limit | Change only the model | A stronger model passes where the small one fails |

Match cases and budgets, and change one factor at a time. Report both verdicts, every attempt, total tokens across all agents, and negative results. Never show evaluated agents held-out cases, reference answers, judge scores or raw rows. Phase 9 is paused, so propose live comparisons in an issue and wait for approval.

To start without a GPU, compare the [first move-columns plan](../../examples/agent-repair-move-columns/plan-a1-saleor-customer-profile.json) with its [revision](../../examples/agent-repair-move-columns/plan-a2-saleor-customer-profile.json). Use the [event log](../../examples/agent-repair-move-columns/events.jsonl) to cite the failed check and describe the smallest repair that addresses it. Mark anything the record cannot establish as unknown, and keep the example plans and events out of model prompts.

## Run focused CPU tests

You need [`uv`](https://docs.astral.sh/uv/). On Linux, macOS or WSL2, run these from the repository root. On native Windows, use the [PowerShell steps](running.md#native-windows).

```bash
env -u UV_PROJECT_ENVIRONMENT uv sync --locked   # may download packages
env -u UV_PROJECT_ENVIRONMENT uv run --no-sync pytest -q --tier cpu tests/core/test_lock.py tests/memory/test_controller_records.py
```

This checks the execution lock and evidence replay from a synthetic run. The [running guide](running.md#tests) covers the full CPU tier.

## Test your platform

Linux is the verified reference. CI passes the full CPU tier on macOS and a portable subset on native Windows, and one contributor has checked that subset by hand on Windows 11. Nobody has yet on macOS. WSL2 has not been run at all. A report from any of them is useful, including one where everything passes.

1. Check the [scope for your platform](running.md#platforms) and install with its steps.
2. Start the [replay](running.md#replay-recorded-runs), open a recorded run, then stop it with Ctrl+C.
3. Run the CPU tests for your platform. That is the [full CPU tier](running.md#tests) on macOS and WSL2, and the [portable subset](running.md#native-windows) on native Windows.
4. Report the commit, OS version, processor (Apple Silicon, Intel or x64), shell, and `uv` and Python versions. Add each command with its exit code and test summary, the first full error, and whether Ctrl+C stopped the replay cleanly.

## Pick a task

The [open issues](https://github.com/harsha711/MigrationLab/issues) list files and acceptance criteria. New here? Start with a [good first issue](https://github.com/harsha711/MigrationLab/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22). These ideas have no issue yet:

| Task | Start in | Done when |
|---|---|---|
| [Profile evidence ingest and queries](#profile-evidence-ingest-and-queries) | [`test_controller_records.py`](../../tests/memory/test_controller_records.py) and the [synthetic run](../../tests/memory/fixtures/synthetic-review) | You report repeated CPU timings and peak Python allocations for ingest and queries, with checks on the returned evidence |
| Test that evidence keeps its scope | [`test_interchange.py`](../../tests/memory/test_interchange.py) and [`test_store.py`](../../tests/memory/test_store.py) | Same-named checks from different runs and attempts stay separate, and missing scope stays null |

### Profile evidence ingest and queries

This example profiles one synthetic run. Each operation gets a fresh temporary SQLite store for each pass. The query store is populated before measurement. The command needs a POSIX shell.

<details>
<summary>Run the profiling example</summary>

```bash
env -u UV_PROJECT_ENVIRONMENT uv run --no-sync python - <<'PY'
import cProfile
import pstats
import shutil
import tracemalloc
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import process_time

from migproto.memory import query, store

fixture = Path("tests/memory/fixtures/synthetic-review")
with TemporaryDirectory() as temp:
    work = Path(temp)
    runs = work / "runs"
    shutil.copytree(fixture, runs / fixture.name)

    for operation in ("ingest", "query"):
        for measurement in ("cpu", "memory"):
            with closing(store.connect(work / f"{operation}-{measurement}.sqlite")) as conn:
                if operation == "query":
                    store.ingest_all(conn, sources=(runs,))
                    function, argument = query.run_detail, fixture.name
                else:
                    function, argument = store.ingest_all, (runs,)

                if measurement == "cpu":
                    print(f"{operation}: cumulative CPU profile")
                    profile = cProfile.Profile(timer=process_time)
                    profile.runcall(function, conn, argument)
                    pstats.Stats(profile).sort_stats("cumulative").print_stats(15)
                else:
                    tracemalloc.start()
                    function(conn, argument)
                    peak = tracemalloc.get_traced_memory()[1]
                    tracemalloc.stop()
                    print(f"{operation}: {peak} peak Python allocation bytes")
PY
```

</details>

For a benchmark report, record workload size, repeats, Python and SQLite versions, and units. Check evidence correctness separately. If you report process memory (RSS), label it separately because it also includes SQLite and other native memory.

## Optional integration work

With Linux and Docker [already running](running.md#before-you-start), start with [Tickets](running.md#tickets). It is the smaller setup and has no second judge. [Saleor](running.md#saleor) is a larger setup, supports model reviews and needs both judges for a pass. A useful report includes the expected failing plan as well as the passing one.

Database developers can use disposable PostgreSQL to test a synchronized lost-update interleaving with known-good and known-bad controls, following [`test_dry_run_race.py`](../../tests/dry_run/test_dry_run_race.py). This exercises concurrent data writes separately from the runner's execution lock.

## Optional model experiments

Check the path with mocked HTTP before using any quota.

```bash
env -u UV_PROJECT_ENVIRONMENT uv run --no-sync pytest -q --tier cpu tests/agents/client/test_compatible_transport.py
```

These tests cover JSON object replies, the completion token cap and token usage. A live endpoint must support all three for the [provider settings](providers.md) that use JSON mode. Model reviews work only with Saleor. Send synthetic data only, and keep secrets and [hidden answers](../../AGENTS.md#hidden-from-evaluated-agents) out of prompts. Get approval before using project GPUs or credits, follow the [33B parameter rule](../../AGENTS.md#current-direction), and report results separately from the benchmarks.

### Resources to investigate

Checked 2026-12-28. Quotas change, and open weights do not imply free hosting.

- **Colab** suits small interactive experiments. Eligible accounts on Google's Gemini plans get 50 Colab compute units with [Google AI Plus](https://support.google.com/accounts/answer/16882689?hl=en) or 200 with [Google AI Pro](https://support.google.com/googleone/answer/14534406?hl=en). Check your account and country. Trials are excluded. Free Colab [does not guarantee GPU access or hours](https://research.google.com/colaboratory/faq.html).
- **Groq** has a [free plan with rate limits](https://console.groq.com/docs/rate-limits) that includes models such as `openai/gpt-oss-20b`. Our [`groq` adapter](providers.md) has been tested only with mocks.
- **OpenRouter** offers [exact `:free` model variants](https://openrouter.ai/docs/guides/routing/model-variants/free). Avoid paid fallbacks and add-ons. This project has no named adapter for it.
- **Cloudflare Workers AI** has a [free daily allocation](https://developers.cloudflare.com/workers-ai/platform/pricing/), with overages charged on the paid plan. This project has no named adapter for it.
- **Coding helpers** can assist with your changes. OpenCode's [free chat](https://opencode.ai/docs/console/api/inference/) works only within OpenCode. [Hermes Agent](https://hermes-agent.nousresearch.com/) can use free models through Nous Portal or a provider you configure. Neither is a supported MigrationLab endpoint.

## What to include in a report or pull request

- The commit, any local changes, and your system and Python version
- The commands, inputs and results, including failures
- What you did not run, and "unknown" for anything you did not record
- For model runs, the exact model, provider, settings, calls and tokens

Remove credentials, usernames, home paths and private data. Keep each pull request to one change. The [contribution rules](../../CONTRIBUTING.md) have more detail.
