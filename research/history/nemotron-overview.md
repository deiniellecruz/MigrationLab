# Earlier work: Nemotron, October 2026

This is a record, not current guidance. The project began with NVIDIA Nemotron 3.5 Lightning on one H100 rented through NVIDIA Brev. That setup is no longer used. Do not combine these results with the Qwen results: the model, checks and settings all differ.

**Model:** `nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4` @ `bee7596271d1495f6992ae224aefde4410e816b8`, 32.9B total parameters counted from the checkpoint.

Full tables, including every failed review, are in the [results](../results/results.md). See also the [serving record](../results/serving.md), the [October report](REPORT.md) and the [published dataset](../snapshots/dataset/README.md).

## Findings

The scenarios, expected outcomes and checks were written in this project. "Matched" means agreement with those expected outcomes, not a pass from Saleor's own tests.

- **Agents revised from evidence.** In run `20261017-214321` (`roles`), failed checks went from 17 to 1 to 0. The fix was adding the missing two-way sync trigger stage.
- **Configuration H, pre-registered.** `parallel` (3 planners per round) matched the expected outcome in 21 of 36 reviews and `single` in 19 of 36, across 9 scenarios. Fisher exact p = 0.81, so **no difference is established**.
- **Configuration K, pre-registered.** `roles` and `single`, both with the schema profile and the dry run with write probe, each matched 11 of 18 (p = 1.0). `roles` used about half the tokens per matched review (156k vs 291k).
- **Fewer halted attempts in K.** Runner attempts that halted on a stage or migration error fell from 73 of 281 in H to 6 of 67 in K. The configurations differ in more than the dry run, so this is not its effect alone.
- **Reliability.** About half of the reviews reached the expected outcome (40 of 72 in H). Three scenarios never did in H: the raw-SQL rename, shortening a column and the irreversible migration.
- **Unfinished migrations.** 18 of 40 passes in H and 8 of 23 in K left the old column in place, with no contract stage.
- **Not finished.** The K0 ablation of the dry run was cancelled after 21 of 36 reviews and not analysed. The comparison with gpt-oss-120b (configuration KB) was never run.

## Setup

![Architecture: the controller sends role prompts to Nemotron 3.5 Lightning on vLLM (Brev H100); pre-runner tools profile the schema and dry-run the plan; the deterministic runner executes the plan against old and new Saleor on one Postgres database and its checks flow back to the planner and into the evidence store](../../docs/images/architecture.png)

![Nemotron 3.5 Lightning (30B-A3B, NVFP4, 32.9B total parameters) on vLLM 0.27.1 on one Brev H100, serving 8 reviews at once; the serving bottlenecks we hit and what we did about each](../../docs/images/nemotron-h100.png)

![vLLM utilization from the server's /metrics counters: 1,130 requests, 19.1M tokens, 32% prefix-cache hits, about 7.5 requests in flight, 562 generated tokens per second for the whole server](../../docs/images/vllm-utilization.png)

## Review UI at the time

The [historical October demo script](https://github.com/harsha711/MigrationLab/blob/1959374/research/history/demo-script.md) describes how these screens were presented.

**Migration activities:** recorded outcomes per scenario, model and topology.

![Migration activities: recorded outcomes per scenario, model and topology](../../docs/images/ui-activities.png)

**Compatibility checks:** run `20261017-214321`, attempt 1 (FAIL), before the agents revised the plan.

![Compatibility checks for run 20261017-214321, attempt 1: which old/new reads and writes broke](../../docs/images/ui-matrix.png)

**Brev batches:** configuration K, scored against labels the agents never see.

![Brev batches: per-scenario results of configuration K](../../docs/images/ui-batches.png)

**New review:** submit a review job to the controller.

![New review: choose a scenario, topology, mode and budget](../../docs/images/ui-review.png)

**Compare approaches:** one rename-note pair from configuration B, with the same model and budget. `roles` passed on attempt 4 with 200,226 tokens. `single` stopped INCOMPLETE when it hit the 300,000-token budget (305,854 used). Both made 13 calls. This is one example, not a rate: in that configuration `roles` passed 1 of 4 and `single` 0 of 5.

![Compare approaches: a recorded rename-note pair from configuration B, roles PASS with 200,226 tokens next to single INCOMPLETE with 305,854 tokens, with token, wall-time, call and failed-checks-per-attempt charts](../../docs/images/ui-compare-approaches.png)
