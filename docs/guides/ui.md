# How the UI works

The UI is a small local web app for reading recorded migration runs. It is read-only: it starts no reviews, calls no model and accepts no input except your browsing. Start reviews from the [command line](running.md).

## Start it

```bash
uv run --no-sync migproto replay        # the committed examples only
uv run migproto ui                      # the examples and your own runs/
uv run migproto ui --port 8766 --db /tmp/scratch.sqlite
```

Both serve http://127.0.0.1:8765/ and need no Docker, Postgres or model.

| Option of `migproto ui` | Meaning | Default |
|---|---|---|
| `--port` | Port to serve on. Use another one if 8765 is busy | `8765` |
| `--runs` | Run directory to load | `runs/` |
| `--db` | Evidence database. Use a scratch file to leave the shared one alone | `data/memory.sqlite` |
| `--host` | Address to listen on. The UI has no login, so keep the default | `127.0.0.1` |

`migproto replay` takes only `--port`. It loads `examples/` into a temporary database and deletes it on exit.

## Pages

| Page | Address | What it shows |
|---|---|---|
| Home | `#/` | One recorded failure and its repair, then every run with search and filters. Tick two to compare them |
| Overview | `#/run/<run>` | The requested change and every attempt, failed ones included |
| Plan | `#/run/<run>/plan/<attempt>` | The plan's stages and SQL, and which stages ran |
| Compatibility checks | `#/run/<run>/matrix/<attempt>` | What the old and new app could do on the shared database, stage by stage |
| Evidence | `#/obs/<id>` | One check in full: scope, steps, error, and the same check in other runs. Selecting a result opens a shorter version in a side panel |
| Compare | `#/compare/<run>/<run>` | Two Saleor runs side by side. Results are never combined |

The Overview draws each attempt as a timeline: the planned steps, when each app was running, and what the runner found at each step. "No failures" means only that no recorded check failed there. "Not reached" means the step did not run.

A compatibility check is described by the steps that ran. A check that stopped at its first step shows only that step.

## Where the data comes from

At startup the UI loads every finished run from `examples/` and `runs/` into the evidence database. A run is finished once it has a `summary.json`. Restart the UI to pick up runs that finish later. Loading only adds: a run already in the database is never changed.

Dry-run reports and the starting table profile are read from the run directory when you open a run. The UI writes nothing under `runs/`, and recorded runs are not fed back into new reviews.

Tokens, model calls and serving settings are not shown. Read them in the run's `summary.json`.

## Rules the UI follows

- Only the runner decides pass or fail. Agent statements are shown as claims.
- Failed attempts stay visible next to the final one.
- Missing information is shown as unknown or not recorded, never guessed.
- A pass covers only what was tested: that data, those versions, that machine.
- Runs of applications other than Saleor are labelled and never compared with Saleor runs.

## For developers

| File | Role |
|---|---|
| `migproto/ui/server.py` | Web server: static files plus JSON at `/api/*`, GET only |
| `migproto/ui/labels.py` | The words for each check and the timeline |
| `migproto/ui/tools.py` | Reads dry-run reports and the table profile of one run |
| `migproto/ui/static/` | The pages (`index.html`, `app.js`, `style.css`); no build step |
| `migproto/memory/adapter.py`, `store.py` | Load run folders into the evidence database |
| `migproto/memory/query.py` | Queries behind each page |

Tests: `uv run pytest -q --tier cpu tests/memory tests/ui`. These need no Docker or Postgres. One of them also runs part of `app.js` when Node.js is installed.
