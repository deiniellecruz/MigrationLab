# Scripts

Run these from the repository root. For installation and the supported local commands, start with the [project README](../README.md).

| Folder | Holds |
| --- | --- |
| `evaluation/` | Judges, scorers and comparisons of recorded runs |
| `export/` | Exporters and the shared safety code they all use |
| `release/` | Test tier checks and the dependency inventory |
| `demo/` | Builds the [demo video](../docs/demo/README.md) from `examples/`. The frozen October 2026 runs in `research/snapshots/demo/` are a separate record |
| `arc/`, `brev/` | Model serving and batches |

Loose files here are the two launchers and two one-off tools: [count model parameters](count_params.py) and [regenerate the Saleor patches](make_scenario_patches.py).

| Task | Entry points |
| --- | --- |
| Watch recorded runs | Use [`migproto replay`](../docs/guides/running.md#replay-recorded-runs) on any targeted platform. The [Bash launcher](replay_examples.sh) is the older POSIX reference and serves the same bundled examples read-only. |
| Run a scripted Saleor review | [Quickstart](quickstart.sh) runs the local Saleor setup, baseline and scripted review without a model. Start Docker first. |
| Check or score a migration | [Saleor judge](evaluation/saleor_judge.py) runs Saleor's regression tests. [Check controls](evaluation/prove_checks.py) exercises the project's own checks. [Rescore](evaluation/rescore_runs.py) and [replay candidates](evaluation/replay_candidates.py) work from recorded runs. |
| Evaluate or compare runs | [Evaluation driver](evaluation/run_evals.py), [dry-run accuracy](evaluation/dry_run_accuracy.py) and [Phase 9 scorer](evaluation/score_phase9.py). Follow the [Phase 9 protocol](../research/decisions/phase9-fixed-draft-pairs.md) for the offline gate and live approval requirements. |
| Export evidence | [Example](export/export_example.py), [dataset](export/export_dataset.py), [demo runs](export/export_demo_runs.py) and [traces](export/export_traces.py). Use a fresh destination and review the data before sharing. |
| Check test tiers or list dependencies | [Tier checks](release/check_tiers.py) and [dependency inventory](release/inventory.py). |
| Run approved cluster experiments | [Cluster scripts](arc/) serve the model, run batches and implement the Phase 9 driver. Verify the allocation and follow the [cluster guide](../docs/guides/serving-arc.md) before starting a job. |

[NVIDIA Brev scripts](brev/) are historical. Cluster batches reuse `supervise.py` in local mode, and scoring and export scripts import `score_scenarios.py`. Keep these dependencies and leave the Brev infrastructure unused.
