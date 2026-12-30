# MigrationLab

[![CPU checks on main](https://github.com/harsha711/MigrationLab/actions/workflows/cpu.yml/badge.svg?branch=main)](https://github.com/harsha711/MigrationLab/actions/workflows/cpu.yml?query=branch%3Amain)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue)](pyproject.toml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

**MigrationLab tests whether a database change keeps both versions of an application working during a rolling deploy.**

During a rolling deploy, old and new application versions share a database. A migration can succeed while the old version starts failing because a column it still reads is gone. MigrationLab runs a staged plan on a disposable database with both versions active during the overlap, and records which compatibility and data checks pass or fail. People or models can write the plan. The runner decides the result.

We're building toward support for **any database and any application**, regardless of language, framework or migration tool. We're also studying whether small language models can use the runner's feedback to repair difficult migrations within a limited inference budget.

## How to contribute

- **Database and migration engineers.** Help design adapters and compatibility checks for databases and migration tools you know. Turn tricky backfills, lock behavior or stage ordering into tests with a plan that should pass and one that should fail. Review the [database roadmap](docs/roadmap.md#databases) or [tell us where the proposed client interface falls short for your stack](https://github.com/harsha711/MigrationLab/issues/15).
- **Backend and systems engineers.** Profile memory use in evidence ingest and queries. Reproduce race conditions, lock contention or deadlocks with controlled concurrent requests, and test that the runner cleans up when work is interrupted. Start with the [CPU tasks](docs/guides/contributing.md#pick-a-task), the [profiling example](docs/guides/contributing.md#profile-evidence-ingest-and-queries) or the [database race tests](docs/guides/contributing.md#optional-integration-work).
- **AI engineers and researchers.** Evaluate small language models with different prompts, on-demand schema context or fine-tuning methods such as LoRA. Compare each change with a baseline on migrations held out from development and training. Match inference budgets and measure how many plans pass the execution checks alongside total token use. Start with the [research hypotheses](docs/guides/contributing.md#research-hypotheses) and [optional model resources](docs/guides/contributing.md#resources-to-investigate).

You can start without a GPU. Pick a [good first issue](https://github.com/harsha711/MigrationLab/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) or follow the [first task with no installation](docs/guides/contributing.md#start-without-installing-anything). See [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Current implementation

Today the runner supports PostgreSQL with two Django applications. Tickets is a small example for running plans you supply. [Saleor](https://github.com/saleor/saleor) is the larger reference app and the only one that currently supports model reviews. The [roadmap](docs/roadmap.md) proposes MySQL support and an application outside Django as separate milestones.

In the demo, an immediate column rename breaks reads and writes in the old version. A second review moves two columns to a new table and shows how the agent uses a failed check to revise its plan.

[![Three-minute captioned demo. A renamed column breaks the old app. In a second scenario, the old app cannot delete a user, so attempt 1 fails. The agent removes a foreign key, and attempt 2 passes.](docs/demo/migrationlab-demo.gif)](docs/demo/migrationlab-demo.mp4)

[Open it as a video](docs/demo/migrationlab-demo.mp4) to pause or skip (3 minutes, captions, no sound) or [read the same review step by step](docs/guides/walkthrough.md). The checks behind its result were written in this project.

## Try it without a GPU

**Replay recorded runs.** You need Git and [`uv`](https://docs.astral.sh/uv/). This runs no migration and calls no model.

```bash
git clone https://github.com/harsha711/MigrationLab.git
cd MigrationLab
env -u UV_PROJECT_ENVIRONMENT uv sync --locked                       # once, may download packages
env -u UV_PROJECT_ENVIRONMENT uv run --no-sync migproto replay       # Ctrl+C stops it, --port N picks another port
```

Open http://127.0.0.1:8765/. The first page shows a plan that broke the old app, and its repair:

![The first page: a timeline of when the old and new app were running at each step, where the first plan failed, and the repaired plan passing](docs/images/ui-home.png)

These commands are for Linux, macOS and WSL2. On native Windows, use the [PowerShell steps](docs/guides/running.md#native-windows). Linux is the verified reference. CI also passes the CPU tests on macOS and a smaller set on Windows. One contributor has checked replay and those tests by hand on Windows 11. Nobody has yet on macOS, and WSL2 has not been run. [Test reports](docs/guides/contributing.md#test-your-platform) are welcome. See [platform scope](docs/guides/running.md#platforms).

**Run the tests without Docker or a database** (Windows has a [smaller set](docs/guides/running.md#native-windows)):

```bash
env -u UV_PROJECT_ENVIRONMENT uv run --no-sync pytest -q --tier cpu
```

**Run a real migration on your machine.** Both options need Linux and a running Docker with Compose. [WSL2](docs/guides/running.md#wsl2) is an untested target. Saleor also needs `libmagic` and a C compiler. Neither option calls a model.

| | Tickets | Saleor |
|---|---|---|
| What it is | Small Django app written for this project | Large open-source Django app, the main research target |
| Start here | [Tickets steps](docs/guides/running.md#tickets) | `bash scripts/quickstart.sh`, after reading [what it changes](docs/guides/quickstart.md#what-it-changes) |
| Prepared plans | One scenario | 16 scenarios |
| Model-written plans and dry run | No | Yes |
| Strict checks with background traffic | No | Rename, move-columns and merge-duplicates only |
| Second judge | None | Saleor's own tests, run separately |

## How it works

![Architecture: an agent proposes a staged plan; a dry run on a separate database copy gives advice; the runner executes the plan with the old and new app on one shared throwaway database and decides; failed checks return to the agent; passing plans go to Saleor's own tests; every attempt is recorded](docs/images/architecture-current.svg)

The diagram shows a model review of Saleor. A plan written by hand goes straight to the runner. Tickets has no second judge.

The runner takes a plan through five stages:

1. **Expand:** add the new structure beside the old one.
2. **Backfill:** copy existing data and keep both places in sync.
3. **Deploy:** start the new app while the old one is still running.
4. **Retire:** stop the old app.
5. **Contract:** remove the old structure.

The runner works on a disposable database and checks reads, writes and data across both versions. It refuses to contract while the old app is running or after an earlier check has failed. In a model review, failed checks go back to the agent for another attempt. See the [architecture](docs/architecture.md).

## Results so far

We study whether agents can use execution results to decide what context to ask for and how much of a migration plan to repair under a limited inference budget. One open hypothesis is that several agents using models totaling at most 33B parameters can outperform both one small-model agent and one strong model. No strong reference model has been run yet. See the [research plan](research/decisions/adaptive-migration-review.md#research-question).

With Qwen3.8-27B on Saleor in December 2026, counting a plan as passed only if both the runner and Saleor's tests passed it:

- **Two easier cases:** one agent and a six-planner swarm each passed 5 of 5 reviews per case. The swarm used about 7 times the tokens.
- **Merging duplicate users:** 0 of 25 counted reviews passed the project's own runner, so Saleor's tests did not run on them, unlike in the two easier cases.

These samples are small and show no advantage for several agents. Read the [full trials](research/decisions/swarm.md) and the [latest pilot](research/decisions/phase5-solo-pilot.md). Earlier [Nemotron results](research/history/nemotron-overview.md) used different settings and are not comparable.

## Limits

- **A pass covers only what was tested:** this data, these versions, these request patterns and this machine. It does not promise zero downtime or safety under concurrency.
- **We wrote the scenarios and the runner's checks.** Saleor's tests are a separate judge, but they cannot see lost data.
- **The SQL guard is not a sandbox.** Read a plan before running it, and never point this tool at a production database.

## Documentation

| To | Read |
|---|---|
| Learn about database migrations | [One-page introduction](docs/about.md) |
| Run plans, tests or a model | [Running guide](docs/guides/running.md) |
| See what comes next | [Roadmap](docs/roadmap.md) |
| Follow one review from failure to repair | [Walkthrough](docs/guides/walkthrough.md) |
| Find anything else, or see where files belong | [Documentation index](docs/README.md) |
| Change the code | [Maintainer and agent rules](AGENTS.md) |

**License:** [Apache-2.0](LICENSE) for the project's own code and recorded data. Saleor excerpts and dependencies have [their own terms](THIRD_PARTY_NOTICES.md). Please report security problems [privately](SECURITY.md).
