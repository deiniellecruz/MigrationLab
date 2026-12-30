# Qwen3.8-27B pilots on a Slurm cluster (2026-12-24 to 2026-12-25)

Three small development pilots, 20 reviews in total. The design and rules were written before
each pilot's results, in `research/decisions/swarm.md`. Older result files are unchanged.

**These pilots do not show which design is better.** There is one review per cell, all four
scenarios are development scenarios, and the pilots differ in settings.

## What we saw

- **No advantage for the swarm yet.** `solo` and `swarm` with scouts ran the same six cells
  (pilots 2 and 3). Each had 4 passes with no known gap. The swarm had one more PASS, but that
  plan does not enforce the change (see below). For irreversible-data-migration we only know
  that the runner's checks passed; whether the change was completed is not measured.
- **The swarm cost more.** Over those six cells it used 838,385 tokens against 207,967 for
  `solo` (4.0 times), and 155 minutes of review time against 66 (2.4 times).
- **`solo` is the baseline to beat.** On both renames it used about 25,000 tokens, against
  58,000 to 65,000 for `single`, which replays the multi-agent call sequence.
- **Nobody solved shorten-note:** 0 real solutions in 6 reviews.

## Every review

| Pilot | Scenario | Topology | Result | Executed plans | Tokens | Minutes | Run |
|---|---|---|---|---|---|---|---|
| 1 | irreversible-data-migration | single | PASS | 3 | 221,559 | 33.5 | 20261224-235556 |
| 1 | irreversible-data-migration | swarm | ERROR (my bug) | 0 | not recorded | 18.3 | 20261224-235632 |
| 1 | raw-sql-rename | single | PASS | 1 | 65,265 | 13.3 | 20261224-232955 |
| 1 | raw-sql-rename | swarm | PASS | 1 | 98,964 | 13.6 | 20261224-234219 |
| 1 | rename-note | single | PASS | 1 | 58,323 | 12.5 | 20261224-232949 |
| 1 | rename-note | swarm | PASS | 1 | 89,773 | 13.2 | 20261224-232952 |
| 1 | shorten-note | single | FAIL | 2 | 69,991 | 14.2 | 20261224-234304 |
| 1 | shorten-note | swarm | PASS, but the limit is not enforced | 1 | 88,521 | 13.3 | 20261224-234312 |
| 2 | irreversible-data-migration | solo | PASS | 2 | 58,844 | 16.7 | 20261225-001056 |
| 2 | irreversible-data-migration | swarm | PASS | 1 | 155,030 | 32.4 | 20261225-002307 |
| 2 | raw-sql-rename | solo | PASS | 1 | 25,671 | 8.6 | 20261224-234207 |
| 2 | raw-sql-rename | swarm | PASS | 1 | 59,108 | 13.1 | 20261224-235043 |
| 2 | rename-note | solo | PASS | 1 | 24,977 | 8.8 | 20261224-233321 |
| 2 | rename-note | swarm | PASS | 1 | 104,224 | 21.8 | 20261224-233324 |
| 2 | shorten-note | solo | FAIL | 2 | 50,173 | 15.8 | 20261224-235510 |
| 2 | shorten-note | swarm | FAIL | 1 | 96,783 | 19.3 | 20261225-000350 |
| 3 | irreversible-data-migration | solo | PASS | 1 | 25,196 | 8.2 | 20261225-003206 |
| 3 | irreversible-data-migration | swarm | PASS | 2 | 231,328 | 36.9 | 20261225-003209 |
| 3 | shorten-note | solo | FAIL | 1 | 23,106 | 7.8 | 20261225-003212 |
| 3 | shorten-note | swarm | PASS, but the limit is not enforced | 2 | 191,912 | 31.8 | 20261225-003215 |

## Settings

- **Model:** `Qwen3.8-27B-FP8`, revision `c3a462cc3d38cf351f3b26cbd763469eeb74ef81`, vLLM
  0.27.1, one RTX PRO 6000 Max-Q. See `docs/guides/serving-arc.md`.
- **All pilots:** 8,192 thinking tokens per call; schema profile, repeat notice and dry run on;
  no tester cases; 6 planners; 5 revisions, 40 calls, 450,000 tokens per review.
- **Pilot 1:** `single` and `swarm`, 3,000 s per review.
- **Pilot 2:** `solo` and `swarm` with 3 scouts, INSERT probes on, 3,000 s per review.
- **Pilot 3:** as pilot 2 with the hang fix, 2,400 s per review.
- Pilots shared one GPU, so times also depend on what else was running.

## Problems found

1. **The runner can pass a plan that does not make the change.** For shorten-note it never
   checks that the 255-character limit exists. Both swarm passes leave the column accepting a
   300-character note, and so does the only earlier pass (`20261018-104955`, Nemotron `single`).
   `scripts/evaluation/rescore_runs.py --replay` now measures this. The runner's own verdict is unchanged.
2. **One bad plan could end a whole swarm review.** A trigger without `WHERE` rewrote every row
   for each row, and the dry run waited 300 s and then crashed. Fixed: that plan now fails its
   dry run after 120 s. The pilot 1 result stays an ERROR.
3. **Same model, same blind spot.** In the first two swarm reviews of shorten-note, 5 of 6
   planners recommended "reject". Different instructions did not produce different ideas there.
4. **irreversible-data-migration is labelled `accept_as_is`,** so staged plans that pass every
   check count as "no match" in the original score. The table above shows the runner's verdict.

Scores on separate axes: `research/results/rescored-2/`.
