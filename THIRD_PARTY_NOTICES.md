# Third-party notices

The [Apache-2.0 license](LICENSE) covers MigrationLab's own code and, since 2026-12-28, its own [recorded data](#recorded-data). It does not relicense the third-party material described here. This file records what was found; it is not a legal conclusion. Items marked "Open" have not been settled, so do not assume that the project's license covers them.

## Saleor

MigrationLab tests migrations against [Saleor](https://github.com/saleor/saleor), commit `0c0e2697`. `migproto setup` clones Saleor into `vendor/`, which is not committed or distributed with this project. MigrationLab is not affiliated with or endorsed by Saleor.

The notice below applies to Saleor-derived material in this repository.

| Path | Material | Status |
|---|---|---|
| `research/scenarios/patches/` | Diffs containing Saleor source lines, plus experimental changes | Saleor-derived |
| `examples/*/agents/search_hits.json` | Recorded search results from Saleor's source | Contains excerpts |
| `research/evaluation/gym/tasks/migration_review.jsonl` | Task prompts that include Saleor search results | Contains excerpts. All 16 prompts reference Saleor source files |
| Other files in `examples/`, `research/snapshots/dataset/`, `docs/` | Generated SQL, plans, logs and sample rows from Saleor's data command | May contain excerpts. Any Saleor text in them stays under the notice below |
| `research/snapshots/demo/runs.tar.xz` | Recorded runs, including search results | Contains excerpts. This notice applies to them |

The following text is copied from Saleor's `LICENSE` file:

```text
BSD 3-Clause License

Copyright (c) 2020-2023, Saleor Commerce
Copyright (c) 2010-2020, Mirumee Software
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.

* Neither the name of the copyright holder nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Python dependencies

These packages are installed separately under their own terms. Their code is not committed here. The table lists direct dependencies and the packages marked for review; versions come from `uv.lock` and licenses are as declared in the installed package metadata.

| Package | Version | Use | Declared license | Status |
|---|---|---|---|---|
| pglast | 8.9 | Direct, runtime | GPL-3.0-or-later | Stronger terms than this project's own. See below |
| psycopg | 3.3.11 | Direct, runtime | LGPL-3.0-only | Installed separately, not distributed here |
| psycopg-binary | 3.3.11 | Through psycopg | LGPL-3.0-only | Installed separately, not distributed here. The libraries inside its wheel were not reviewed |
| certifi | 2026.11.20 | Transitive | MPL-2.0 | Installed separately, not distributed here |
| langfuse | 5.4.0 | Direct, runtime | MIT | Listed |
| requests | 2.34.2 | Direct, runtime | Apache-2.0 | Listed |
| pytest | 9.2.0 | Direct, development | MIT | Listed |

`uv.lock` holds 37 third-party packages. List them all with `scripts/release/inventory.py`. The script does not see code bundled inside binary wheels. Distributing an environment, container image or bundled application would need the complete notices for everything inside it.

MigrationLab imports `pglast`, which declares GPL-3.0-or-later. This repository contains only MigrationLab's own source and does not include `pglast`. If you distribute something that bundles the two, such as an image or installer, the GPL's terms may apply to the whole. See the [pglast notes](docs/guides/pglast.md).

## Recorded data

Harsha chose the project's existing [Apache-2.0 license](LICENSE) for the recorded data on 2026-12-28, so one license covers both the code and the data. It applies to MigrationLab's own material in:

- `research/snapshots/dataset/`
- `research/snapshots/demo/runs.tar.xz`
- the recorded runs in `examples/`
- the recorded results in `research/`

It covers only rights the project holds. Whether AI-generated text is protected by copyright varies by country, and this file takes no position on that. Saleor excerpts inside the data stay under [Saleor's notice](#saleor).

These are the terms of the models that produced the recorded output, read on 2026-12-28:

| Model | Recorded in | Model license | What the terms say about output |
|---|---|---|---|
| Nemotron 3.5 Lightning, revision `bee7596` | Dataset and demo archive | [OpenMDW-1.1](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4/blob/main/LICENSE) | It "does not impose any restrictions or obligations" on using, modifying or sharing output |
| Qwen3.8-27B-FP8 | `examples/agent-repair-move-columns/` and results in `research/` | [Apache-2.0](https://huggingface.co/Qwen/Qwen3.8-27B-FP8/blob/main/LICENSE) | No separate terms for output |
| gpt-oss 120B, through Ollama's cloud | `examples/live-ordering-revision/` | [Apache-2.0](https://huggingface.co/openai/gpt-oss-120b/blob/main/LICENSE) | No separate terms for output. [Ollama's terms](https://ollama.com/terms) say it claims no ownership of outputs |

No model weights are committed. The seed rows are synthetic, as the [dataset README](research/snapshots/dataset/README.md) explains.

## Images and video

Harsha confirmed on 2026-12-28 being the sole creator of the demo video, GIF, social preview and diagrams in `docs/images/` and `docs/demo/`. Claude Skills helped make the older diagrams, UI screenshots and performance charts. No third-party asset was reported. Some images name other products, such as Saleor, NVIDIA and vLLM, only to say what was used. Those names belong to their owners.

## Used but not distributed

| Item | Terms |
|---|---|
| Postgres and Valkey container images | Open: not checked |
| vLLM and NeMo Gym | Open: not checked |
| Qwen, Nemotron and gpt-oss models | See [recorded data](#recorded-data). No weights are committed |
| Olist dataset | CC BY-NC-SA 4.0, as stated in `migproto/apps/saleor/olist.py`. Users download it themselves. The CSV files in `tests/fixtures/olist-mini/` are described in `tests/apps/test_olist.py` as hand-written synthetic text, not Olist data |
