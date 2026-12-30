# Changelog

## [0.1.0] - Unreleased

A planned source-only release of a research tool. v0.1.0 has not been approved, tagged or released, and interfaces may change.

### Added

- **Staged runner** that runs a plan while old and new app versions share one disposable PostgreSQL database. It checks reads, writes and data, and refuses to remove old structure while the old app is running or after an earlier check has failed.
- **Saleor support** with agent reviews through an OpenAI-compatible endpoint, a dry run that only advises, and strict checks for rename, move-columns and merge-duplicates. `solo` is the default.
- **Tickets example** with prepared plans and its own locked environment. It has no planner, dry run, strict checks, background traffic or second judge.
- **Tickets `state_only` schema validation** that compares the schema before and after `migrate` and fails on a detected change. It does not check row changes and has [other limits](docs/guides/adapters.md#state-only-migrations). Saleor still uses its earlier `sqlmigrate` text check for `ALTER`.
- **Second judge** that runs Saleor's own account tests on Saleor plans.
- **Replay** of five recorded examples with `migproto replay`, including failed attempts and calling no model.
- **Replay JSON** export and import as `migproto.replay/v1`.
- **Quickstart** `scripts/quickstart.sh` for prepared Saleor plans without a model.
- **Database and migration interfaces** with PostgreSQL and Django implementations only.
- **Test tiers,** including a CPU tier that needs no services.
- **Experimental provider settings** for Ollama, OpenAI, Groq and Anthropic, tested with mocked HTTP only.

### Changed

- The UI is now read-only and shows runs only: a run list, and an overview, plan and compatibility checks for each run. Starting reviews, chat, batch and approach pages, guided tours and the `--read-only` option were removed. Start reviews from the command line.
- Each attempt is drawn as a timeline of its steps, showing when each app was running and where checks failed. The home page opens with one recorded failure and its repair.
- A compatibility check is labelled by the steps that ran. A failed delete was shown as "writes → reads".
- Setup checks for a C compiler and `libmagic` first, and recovers from an interrupted Saleor download. The quickstart shows Docker's own error message.
- Dataset and demo exports require an explicit `--out` outside protected snapshots. Example exports require a new fixture name.
- A failed Django `sqlmigrate` check is recorded and stops the run before the migration is applied.

### Recorded experiments

These are Saleor only. Settings differ between experiments, so their numbers cannot be compared. The runner checks were written by this project.

- **Merge-duplicates, Qwen3.8-27B-FP8.** Our runner passed 0/25 counted reviews. Saleor's tests weren't run because no plan passed. [Record](research/decisions/swarm.md#results-of-both-merge-duplicates-trials-2026-12-26)
- **Rename and move-columns, Qwen3.8-27B-FP8.** `solo` and the six-planner `swarm` each passed both judges in 5 of 5 reviews per case. This shows no advantage for either. [Records](research/decisions/swarm.md#trial-on-the-rename-case-with-the-strict-checks-2026-12-25)
- **Earlier work** includes a [Phase 5 pilot](research/decisions/phase5-solo-pilot.md#pilot-results-2026-12-27) and [Nemotron results](research/history/nemotron-overview.md).

No strong reference model has been run.

### Known limits

- Only Saleor and Tickets are supported, both on Django and PostgreSQL.
- A pass covers only the tested data, versions, request patterns and machine. It does not establish zero downtime or concurrency safety.
- Saleor's tests can miss lost data.
- Without strict checks, the runner can pass a Saleor plan that leaves the old column in place.
- The SQL guard is a denylist and is not a sandbox. Do not use a production database.
- The UI has no login. Keep it on `127.0.0.1`.
