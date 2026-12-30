# Documentation

## Find what you need

| I want to | Read |
|---|---|
| Learn what this is in one page | [Introduction](about.md) |
| Try the project | [README](../README.md#try-it-without-a-gpu) |
| Run Tickets, Saleor, a model or the tests | [Running guide](guides/running.md) |
| See what comes next | [Roadmap](roadmap.md) |
| Contribute | [Contribution rules](../CONTRIBUTING.md) |
| Find a first task for any hardware | [Contributing guide](guides/contributing.md) |
| See how a failed plan was repaired | [Walkthrough](guides/walkthrough.md) |
| Understand how the parts fit together | [Architecture](architecture.md) |
| Browse recorded runs | [UI guide](guides/ui.md) |
| Read or change a run record | [Contracts](contracts/README.md) |
| Understand the second judge | [Saleor's own tests](../research/evaluation/saleor-judge/README.md) |
| Quote a result | [Design trials](../research/decisions/swarm.md), [latest pilot](../research/decisions/phase5-solo-pilot.md), [first Qwen pilots](../research/results/results-qwen-pilots.md) |
| See the research question and what is built | [Adaptive review decision and tracker](../research/decisions/adaptive-migration-review.md) |
| Serve the model on a Slurm cluster | [Cluster guide](guides/serving-arc.md) |
| Look up the October 2026 work | [Nemotron overview](../research/history/nemotron-overview.md) |

## Repository map

Harsha maintains the whole repository. [AGENTS.md](../AGENTS.md) holds the rules for people and coding agents; the agent layer adds [its own](../migproto/agents/AGENTS.md).

| Path | What belongs there |
|---|---|
| `migproto/` | The Python package. See [its layers](#inside-migproto) |
| `tests/` | Tests, in folders that follow the package |
| `docs/` | Guides, architecture and record formats |
| `examples/` | [Recorded runs](../examples/README.md) (do not edit by hand), and the Tickets app in `apps/tickets/` |
| `scripts/` | Launchers, scoring, exports, release checks and GPU batches. See the [script index](../scripts/README.md) |
| `research/` | Scenarios, evaluation, results and history. See the [research index](../research/README.md). You can use the tool without reading it |
| `runs/`, `data/`, `vendor/` | Local output and the Saleor checkout. Never commit |

### Inside `migproto/`

Imports point down this list. A package may use anything below it, except where noted.

```text
cli.py            commands; loads what each one needs
ui/               read-only pages over recorded runs. Uses memory/
memory/           evidence store and queries. Never runs anything
agents/           loop.py runs a review
  repair/           fixes for part of a plan, and the failure lookup
  topologies/       single, solo, swarm
  prompts/          request, scenario facts, role prompts, reply schemas
  client/           model client, budget, tracing
runner_api.py     the only way to run a plan
dry_run/          tries a plan on a copy. Advisory, never a verdict
runner/           stages, checks, strict checks, traffic. Decides the verdict
apps/             saleor/ and tickets/: setup, seed, servers, own checks. Independent of each other
definitions/      scenarios, plan format, start-data profile, merge data and rules
databases/        base.py is the interface; postgresql/ is the only vendor. New databases go here
core/             settings, run log, lock
```

- `ui/` and `memory/` import only each other and `definitions/`.
- `evals.py` scores saved reviews and imports nothing. Agents never see it.
- No package cycles remain. Inside `runner/`, `strict.py` loads `strict_merge.py` and `strict_move.py` only when called, because both import it.

`research/history/`, `examples/` and `research/snapshots/dataset/` are records and still name older paths, such as `migproto/seed.py` or `proposals/scripted/`. Most file names did not change, so search by name.

## Where new files go

**Documents**

| Folder | Use it for |
|---|---|
| `docs/guides/` | How to do something with the current code |
| `docs/design/` | Designs for planned product work, with their status |
| `docs/contracts/` | Record formats |
| `docs/images/`, `docs/demo/` | Images used by documents, and the demo video |
| `research/` | Experiment decisions, results, evaluation data and finished work. The [research index](../research/README.md) says which folder |

**Tests**

| Folder | Covers |
|---|---|
| `tests/core/`, `tests/definitions/`, `tests/apps/` | The packages of the same name. Plan validation is in `definitions/` |
| `tests/databases/postgresql/` | PostgreSQL code, including the SQL guard |
| `tests/runner/` | Plan execution, backend adapters, verdicts, strict checks and triggers |
| `tests/dry_run/` | Dry run, its optional probes and failure context |
| `tests/agents/` | The review loop, with `client/`, `prompts/`, `topologies/` and `repair/` as in the package |
| `tests/memory/`, `tests/ui/` | Evidence store and replay, and the UI. Both use `tests/memory/fixtures/` |
| `tests/evaluation/` | Scoring, batches, rescoring and trace exports |
| `tests/release/` | Quickstart, safe exports and publication checks |
| `tests/gym/` | NeMo Gym server and task isolation |

Folders follow `migproto/`. Do not import from one test file into another. Put shared helpers in `conftest.py` or a helper module such as `tests/agents/agent_fakes.py`. A helper module used from another folder needs its own folder in `pythonpath` in `pyproject.toml`.

Mark any test that needs a service or local files, so that it stays out of the CPU tier. See [test tiers](guides/tiers.md).
