# Three-minute demo

[migrationlab-demo.mp4](migrationlab-demo.mp4): a migration fails with the old and new app running,
the agent repairs its plan from the evidence, and the repaired plan passes. The video has captions
and no sound. [migrationlab-demo.gif](migrationlab-demo.gif) is the same video as a GIF, for the README.

## Narration

Read each line when the time comes up, for a live talk or a voice-over.

| Time | Say |
|---|---|
| 0:00 | Most apps cannot shut down while their database changes. For a while, the old and new versions both serve users. |
| 0:09 | If the change breaks the version that is still running, users get errors, even when every test has passed. |
| 0:17 | Here is an example recorded with an open-source app. We rename one column. All 110 of the app's own tests that we ran pass. |
| 0:26 | But the old app still asks for the old name. Reading, saving and creating a user all fail. |
| 0:38 | MigrationLab finds this before users do. An AI agent writes a step-by-step plan, and a runner tries it on both versions. |
| 0:47 | The agent only proposes. The runner decides. Now watch it handle a harder change: moving two columns to a new table. |
| 0:54 | This is a recorded review with a 27-billion-parameter model. Its first draft has an SQL error. The dry run reports it. |
| 1:02 | The second draft runs, but users cannot be created. The third fixes that, and one warning is left. |
| 1:10 | The agent has no dry-run fixes left, so this plan goes to the real test. |
| 1:17 | The runner starts the old app, builds the new table beside it, and copies the rows. The old app keeps serving throughout. |
| 1:27 | Then the new app starts, and the runner checks that each version can read what the other saved. |
| 1:35 | But the old app cannot delete a user. The runner refuses to drop the old columns, so no data is removed. |
| 1:44 | Attempt 1 fails. 147 background requests hit errors. In a live app, real people would have seen them. |
| 1:57 | The runner's evidence goes back to the agent. It finds the cause and removes the link that blocked the delete. |
| 2:07 | That has a cost, which a person should review: the database no longer enforces the link itself. |
| 2:16 | Attempt 2 starts again from the same data. The old app serves requests while the new table is built and filled. |
| 2:26 | This time both versions agree at every step, including deletes. The old app is stopped before the old columns go. |
| 2:39 | Attempt 2 passes all 65 checks. No request failed. The app's own tests, a separate judge, passed too. |
| 2:49 | This is one recorded review, not a success rate. A harder case, merging duplicate users, is still unsolved. |

## Where the facts come from

The video talks about "an app" and "users" because the problem is not specific to one product. The recorded app
is Saleor, an open-source shop, and its "users" are Saleor customers. Table and column names are shown as recorded.

- **Both attempts, the dry runs, the SQL change and the counts:** read by `scripts/demo/build_data.py`
  from [`examples/agent-repair-move-columns`](../../examples/agent-repair-move-columns).
- **The rename's errors:** [`examples/unsafe-rename`](../../examples/unsafe-rename). The 110 passing
  tests are four of Saleor's account test files ([research/history/REPORT.md](../../research/history/REPORT.md)); that number is written
  into the scene by hand.
- **Saleor's own tests on the final plan:** launch 1 in
  [phase5-solo-pilot.md](../../research/decisions/phase5-solo-pilot.md).
- The two test runs are played faster than they happened. The model's thinking time is not shown.

## Questions people may ask

- **Did the agent really fix it alone?** Yes, in this review: it got the failed checks and wrote the
  second plan. The second review with the same settings used up its model calls before the real test.
- **Is this a zero-downtime guarantee?** No. It covers the conditions that were tested, on one machine.
- **Why not just use Saleor's tests?** Run the usual way, one version with its own database, they
  passed the rename that breaks the old app. We do use them as a second judge, on the migrated
  database, but they cannot see lost data.
- **Is removing the foreign key a good idea?** It is a trade-off. The database no longer prevents a
  profile without a user. A person should review it.

## Change the video

Needs Node 22 or newer, Google Chrome and ffmpeg. Rendering takes about 40 seconds.

```bash
uv run python scripts/demo/build_data.py                       # facts from examples/
node scripts/demo/render.mjs docs/demo/migrationlab-demo.mp4   # video and captions
```

Then remake the GIF from the new video:

```bash
ffmpeg -y -i docs/demo/migrationlab-demo.mp4 -filter_complex "fps=5,split[a][b];[a]palettegen=max_colors=128:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" docs/demo/migrationlab-demo.gif
```

To watch it in a browser instead, open `scripts/demo/demo.html`: space pauses, arrow keys move 5 seconds.
