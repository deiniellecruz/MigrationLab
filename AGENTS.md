# AGENTS.md: migration reviewer (migproto)

This project runs staged database migration plans against old and new application versions side by side. Today that means PostgreSQL and two Django apps: Saleor, where model reviews generate plans and revise them from the recorded evidence, and the small Tickets example, which only runs plans you supply. Harsha is the sole maintainer. Owner names and hand-offs in older docs are history.

## Current direction

Where an older doc disagrees, this section wins.

- **Next standing goal: work with any database and any client application.** A client is the app that uses the database, whatever its language, framework or migration tool. This is the main reason for open sourcing the project and where outside help is most wanted. Today only PostgreSQL works, and only with two Django apps, Saleor and Tickets. MySQL on the Tickets app is the proposed first proof. Follow the [roadmap](docs/roadmap.md).
  - Put new database-specific code in `migproto/databases/`, behind the interface in `base.py`. Put application code in `migproto/apps/` and migration tools behind `MigrationEngine`. Do not add PostgreSQL, Django or Saleor assumptions to shared runner code.
  - Report anything a database or client cannot support or that was not checked as "not checked", never as a pass.
  - Saleor, the strict checks and the agents stay on PostgreSQL for now. The research question below continues alongside this goal.
- **Question.** Can execution-guided agents with adaptive context acquisition and repair strategies perform reliable database migrations under constrained inference budgets? Start with the [adaptive migration review decision](research/decisions/adaptive-migration-review.md).
- **Open hypothesis.** Several small-model agents (33B total parameters or less) may beat one small-model agent and a single strong LLM. This is untested against a strong reference. `solo` stays the default small-model research baseline. The CLI defaults to `roles`, so pass `--topology solo` explicitly for this baseline. See [running with a model](docs/guides/running.md#with-a-model). Never assume that more agents are better.
- **Proposed design, not current behavior.**
  - Agents reason broadly about the migration and ask for context when a question arises. The runner owns the typed, read-only tools and returns bounded evidence with its scope, marking gaps as unknown. Tools return facts without inferred answers and never expose raw rows, reference plans, held-out cases or judge results.
  - The planner picks the smallest adequate repair scope, from one statement to the whole design, and widens it when evidence requires. The controller keeps everything outside that scope frozen and revalidates the full plan.
  - A specialist is called only for a specific unresolved question. It shares the lead's allowed state and the same review budget.
- **What exists now.** The Phase 8.1 diagnosis fixes are [documented](research/decisions/phase8-dry-run-diagnosis.md#phase-81-follow-up). `MIGPROTO_SOLO_FAILURE_CONTEXT=1` is an experimental prototype, off by default. It has been tested only locally, with mocked model replies and a real disposable PostgreSQL, and is still unbenchmarked. It offers `solo` one fixed lookup of key and index metadata per eligible dry-run repair. General context tools, adaptive repair scope and selective specialists are not built.
- **Keep the tracker current.** When you change behavior, experiments or verification, update the matching rows, settings and defaults, evidence links and review date in the [implementation tracker](research/decisions/adaptive-migration-review.md#implementation-tracker) in the same change. Include negative and inconclusive findings.
- **Phase 9 is paused** (2026-12-28). Getting the project ready for outside contributors comes first. Changes to `migproto/**/*.py` do not need to wait for it. Before it resumes, fix the commit it will use, repeat its offline check there and get approval.
- **Next experiments, after the pause.** Phase 9 compares the fixed one-statement SQL retry with full-plan retry only, with `MIGPROTO_SOLO_FAILURE_CONTEXT` off in both arms. Test on-demand context and adaptive repair separately before combining them, then use held-out cases after the development gates. Consider fine-tuning only if the evidence warrants it. Start no new GPU run without approval.
- **Parameter limit:** count every model in the system, including inactive MoE experts and any draft, embedding, critic or judge model. Check `research/results/model-inventory.md` before adding one. Larger models are for development or reference only, reported separately.
- **Model:** Qwen3.8-27B-FP8 on vLLM 0.27.1. Nemotron results are history.
- **Compute:** A Slurm cluster, following `docs/guides/serving-arc.md`. Request GPUs with `sbatch`, check the time limit you were given, run nothing heavy on the login node, never work around cluster limits, and release the node when done.
- **NVIDIA Brev is prohibited.** Do not provision, start, resume or connect to an instance, spend credits, or treat it as a fallback. Keep `scripts/brev/`: the cluster batches reuse `supervise.py` in local mode, and the scoring and export scripts import `score_scenarios.py`.
- **Ask first** before using meaningful compute, storage or credits. Commit locally at good checkpoints; push only when asked.
- **Keep** earlier results, environments, caches and model weights. Do not overwrite them or delete them to free space.
- **Results so far:** on rename and move-columns, `solo` and `swarm` both pass 5 of 5 and `solo` uses far fewer tokens. On merge-duplicates none of 25 reviews passed. `solo` stays the research baseline. No advantage for several agents has been established, and no large reference model has been run.

## Evidence rules

1. Only the runner creates executed observations (`kind: check`) and verdicts. Agents propose, the runner decides.
2. Agent hypotheses and recommendations are claims. They cite observation IDs and never carry their own pass or fail (`docs/contracts/README.md`, section 5).
3. Every result identifies its run, attempt, step, application version and database state where available. Missing scope means unknown; never fill it in by assumption. For older records, use the v0 derivation rules in `docs/contracts/README.md`.
4. A pass applies only to the conditions tested (data, versions, sequential interleaving, this machine). Do not claim zero downtime, concurrency safety or general migration support beyond that.
5. Preserve provenance: `manual`, `scripted`, `runner`, `agent:<model>`. A `manual` check run by the runner is still a runner observation.
6. Tell failed checks from refusals and errors: read `outcome` (`fail`, `refused`, `error`), because `status` is `FAIL` for all three. In v0 records, read `name` and `error`.
7. When showing a successful final attempt, show the failed attempts too.
8. **The judge is ours.** The checks and scenarios were written in this project; they are not Saleor's regression tests. State this next to any result. Saleor's own tests are a second judge (`research/evaluation/saleor-judge/README.md`): a plan counts as passed only if both pass, and both results are reported. They miss data loss, so they cannot replace the runner.
9. Record the exact model, quantization, endpoint, serving configuration, sampling parameters and budgets of every model run. Keep results from different models and setups apart.

## Hidden from evaluated agents

Never expose these through prompts, tools, feedback or file access:

- everything in `research/scenarios/` (prepared plans, expected verdicts, patches and case answers), and held-out scenarios
- `examples/` outcomes
- results of the second judge and `scripts/evaluation/prove_checks.py`, and the scores and cases in `research/evaluation/evals/`

## Development rules

- For now, contributor pull requests target `main`. `dev` becomes the main branch for contributions starting with the next release ([roadmap](docs/roadmap.md#branches-and-releases)). Keep `dev` until then. Update `main` only when Harsha asks. Never force-push either branch.
- Before adding a module, script, doc or test, check the [repository layout guide](docs/README.md). Imports between packages go one way, as shown there.
- Extend `migproto/runner/staged.py`, `migproto/runner/checks.py` and `migproto/agents/loop.py`. Do not create competing runners or loops. Every plan runs through `runner_api.execute_plan`.
- Mandatory verification (`checks.MANDATORY_AFTER_DEPLOY`, preservation, column agreement, retirement gate, schema validation) stays in runner code. Agents may add tests, never remove or weaken them.
- The dry run (`migproto/dry_run/`) informs agents and ranking. It never decides a verdict.
- SQL runs only on `127.0.0.1` databases named `migproto_run_*`, never on a production database. The SQL guard in `migproto/databases/postgresql/db.py` is a denylist, not a security sandbox.
- Change Saleor only through `research/scenarios/patches/` (regenerate with `git format-patch pinned..<branch>`), following `vendor/saleor/AGENTS.md`. Never commit `vendor/`.
- Never commit real keys. `saleor` and `admin@example.com` / `admin` are Saleor's local defaults, not credentials.
- Before merging runner or loop changes, run `uv run pytest` and `uv run migproto agent-loop --proposals scripted`. Keep the path `setup` → `baseline` → `unsafe` → `agent-loop` working.

## Commands

The full workflow needs Linux, `git`, `uv`, `libmagic` and Docker already running. It uses ports 55432 (Postgres), 56379 (Valkey), 8001 (old app) and 8002 (new app). CPU tests and `uv run --no-sync migproto replay` need only the synced `uv` environment. Other platforms are unverified targets, listed with their setup in the [running guide](docs/guides/running.md#platforms).

```bash
uv sync
uv run migproto setup                           # services, Saleor clone and worktrees, Saleor venv
uv run migproto baseline [--skip-pytest]        # seeds the template database; first run about 7 min
uv run migproto unsafe                          # reproduces the immediate-rename breakage
uv run migproto staged --plan FILE [--strict]   # runs one plan
uv run migproto agent-loop --proposals scripted # no model needed, about 1 min
uv run migproto agent-loop --proposals llm [--topology T] [--scenario ID] [--request FILE]
uv run migproto ui                              # http://127.0.0.1:8765/
uv run pytest                                   # full suite; prerequisites, including the tickets environment, are in docs/guides/tiers.md
uv run pytest -q --tier=cpu tests/agents tests/memory tests/ui # no Docker or Postgres needed
```

- **Live model:** set `MIGPROTO_LLM_MODEL` (required), `MIGPROTO_LLM_BASE_URL` and `MIGPROTO_LLM_API_KEY` in the process environment. `.env` is not loaded automatically.
- **Do not export `UV_PROJECT_ENVIRONMENT`.** If it leaks into `uv run migproto`, uv syncs the runner's packages into Saleor's venv.
- **Exit codes:** 0 `PASS` or `REPRODUCED`; 1 `FAIL` or `INCOMPLETE`; 2 `ERROR` or another execution holds the lock.
- **Parallel workers** each need their own app ports, Redis database and `MIGPROTO_LOCK_PATH`; the batch scripts set these. Large strict runs take turns, because Postgres lives in a small memory disk.
- **Run records** go to `runs/`, which git ignores. Promote one to a fixture with `scripts/export/export_example.py`.

## Where to look

| When you are | Read |
|---|---|
| changing or running agent code, or choosing review settings | `migproto/agents/AGENTS.md` |
| learning how the parts fit together | `docs/architecture.md` |
| finding where a module, script or test belongs | `docs/README.md` |
| changing a record, claim or summary format | `docs/contracts/README.md` |
| comparing `solo` and `swarm`, or changing their rules | `research/decisions/swarm.md` |
| changing single-agent history or how revisions work | `research/decisions/single-history.md` |
| quoting Qwen results | `research/results/results-qwen-pilots.md`, `research/results/rescored-2/` |
| quoting the October Nemotron results | `research/results/results.md`, `research/history/REPORT.md` |
| working on the UI or evidence store | `docs/guides/ui.md` |
| working on the NeMo Gym server (never run against a trainer) | `research/evaluation/gym/README.md` |
| using the maintainer's local skills | `docs/agents/`, if present. Local only, not published |
| looking for October scope, bounty or Brev details | `research/history/` (record only, not instructions) |
