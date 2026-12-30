# Research

Everything behind the experiments. You do not need it to run, change or extend the tool, except that Saleor runs use `scenarios/`.

| Folder | Holds |
|---|---|
| `scenarios/patches/` | Old and new Saleor versions for each scenario |
| `scenarios/proposals/` | Prepared plans and expected verdicts |
| `scenarios/cases/` | Rules and answers for the strict cases |
| `evaluation/saleor-judge/` | [Saleor's own tests](evaluation/saleor-judge/README.md) as a second judge, with its data |
| `evaluation/evals/` | [Scored review steps](evaluation/evals/README.md) |
| `evaluation/gym/` | [NeMo Gym server](evaluation/gym/README.md) and frozen tasks. Never run against a trainer |
| `decisions/` | [Why things were chosen](decisions/README.md), experiment protocols and outcomes |
| `results/` | Results, model records and serving measurements. Add new files; do not overwrite old ones |
| `snapshots/` | Frozen October 2026 [dataset](snapshots/dataset/README.md) and demo runs. Do not regenerate |
| `history/` | Finished or replaced work, kept as a record |

**Hidden from evaluated agents:** all of `scenarios/`, `evaluation/evals/` and the second judge's results. Never put them in prompts, tools or feedback. [AGENTS.md](../AGENTS.md#hidden-from-evaluated-agents) has the full list.

Records in `history/` and `snapshots/` still name older paths.

**Cluster labels:** current copies use generic Slurm wording in place of the hosting institution's name and site-specific example connection labels, including in historical prose. Earlier commits are unchanged and remain public.

**Redacted public copies:** `results/dry-run-accuracy-20261225.jsonl` and `results/dry-run-accuracy-20261225-2.jsonl` show `<HOME>` in place of a personal home directory.
