# pglast and its license

MigrationLab is Apache-2.0, but it needs [`pglast`](https://pypi.org/project/pglast/) 8.9 at run time, and `pglast` declares GPL-3.0-or-later. This repository contains only its own source, and `pglast` is installed separately. Harsha plans to replace it. This page is not legal advice.

## Ways to distribute

| Option | Decide or verify before release |
|---|---|
| Publish only the approved original source and dependency metadata, with separate dependency installation | Review the actual imports, dependency relationship and artifacts with the rights holders and qualified counsel. Verify that the source archive and any project wheel contain only the approved files. A separately downloaded dependency, package manager, optional extra or subprocess boundary does not decide whether the works form a covered combination. |
| Distribute a build containing pglast | Inventory the actual wheel, image or installer and any native components. If the distribution is a covered combination, review GPLv3 section 5 for the terms of the combined source work and section 6 for corresponding source when covered object code is conveyed. Confirm permission from the relevant rights holders, preserve notices and verify how recipients obtain the matching source. This can require choosing different release terms from an Apache-only release. [GPLv3 text](https://opensource.org/license/gpl-3.0) |
| Replace pglast to pursue a permissively licensed release | Verify the replacement and bundled grammar or native code licenses. Replace every required behavior below, rerun the controls and inspect the release artifacts before changing dependency metadata. Confirm third-party notices and data rights separately. |

## Replacement scope

The dependency is used in process and reaches both the runner and agent workflows. Substituting a tokenizer alone would leave several call sites without equivalent behavior.

- [Plan checks](../../migproto/definitions/plans.py) use statement ASTs and nested function calls to distinguish no-effect stages from SQL with side effects. Unparseable SQL is left to the runner for an executed result. Keep the existing classification of pure queries and session commands, `SELECT INTO`, and potentially effectful functions.
- [Agent facts](../../migproto/agents/prompts/facts.py) validate PostgreSQL syntax, count statements, parse PL/pgSQL bodies, and inspect trigger ASTs for illegal `WHEN` clauses. [Single-statement retry](../../migproto/agents/repair/sql_retry.py) uses the parser to check the replacement's statement count.
- [Dry-run diagnosis](../../migproto/dry_run/dry_diagnose.py) uses token types and offsets, [lock diagnostics](../../migproto/dry_run/dry_move_locks.py) inspect statement types, and [swarm](../../migproto/agents/topologies/swarm.py) uses AST rendering for normalization.

No replacement has been selected or tested. Prototype locally against the plan validation cases and the [feedback](../../tests/agents/prompts/test_feedback.py), [SQL retry](../../tests/agents/repair/test_solo_sql_retry.py), [diagnosis](../../tests/dry_run/test_dry_run_diagnose.py), [lock](../../tests/dry_run/test_dry_move_locks.py), [swarm](../../tests/agents/topologies/test_swarm.py) and [quickstart SQL](../../tests/release/test_quickstart.py) tests. Compare accepted and rejected statements, check outcomes and normalized SQL against the current behavior. Confirm the existing scripted Saleor run and Tickets runner controls on their disposable databases before adopting a replacement. Keep experimental results from the two parser configurations separate.
