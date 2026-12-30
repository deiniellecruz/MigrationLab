# Replay documents (`migproto.replay/v1`)

A replay document is one finished run in one JSON file. Importing it creates a normal run directory, which the existing adapter, store and UI read without changes.

A replay shows an earlier result. It does not execute a migration, and it is not a new benchmark result.

- Format: [replay-v1.schema.json](../contracts/replay-v1.schema.json)
- Code: [interchange.py](../../migproto/memory/interchange.py)
- Meaning of each record: [contracts.md](../contracts/README.md)

## Use it

From the repository root in Bash, set `source_run` to a finished run directory, then export, import and open it:

```bash
(
set -e
source_run=tests/memory/fixtures/v1-synthetic-staged   # or set a finished local run directory
replay_tmp="$(mktemp -d)"
trap 'rm -rf -- "$replay_tmp"' EXIT

while IFS= read -r variable; do
  case "$variable" in
    MIGPROTO_LLM*|LANGFUSE_*|UV_PROJECT_ENVIRONMENT|UV_ENV_FILE) unset "$variable" ;;
  esac
done < <(compgen -e)

uv run --offline --no-sync --no-env-file python - "$source_run" "$replay_tmp" <<'PYTHON'
import sys
from pathlib import Path
from migproto.memory import interchange

root = Path(sys.argv[2])
doc = interchange.export_run(sys.argv[1])
replay_file = root / "run.json"
replay_file.write_text(interchange.dumps(doc), encoding="utf-8")
print(interchange.write_run(interchange.loads(replay_file.read_bytes()), root))
PYTHON

uv run --offline --no-sync --no-env-file migproto ui --host 127.0.0.1 \
  --db "$replay_tmp/evidence.sqlite" --runs "$replay_tmp/examples"
)
```

The UI lists the imported fixture alongside the committed examples. Stop the UI with Ctrl+C to remove the temporary directory.

To add a run to a store you already have open, call `ingest_document(conn, doc, root)`.

## Contents

| Key | Holds |
|---|---|
| `schema_version` | Always `migproto.replay/v1`. Any other value is refused |
| `run_id` | Run directory name |
| `recorded_run_id` | Run ID inside the records. It differs from `run_id` in an exported copy, and is null if the records name none |
| `summary`, `manifest` | Both files as recorded. `manifest` may be null |
| `events` | Every event in order: attempts, stages, checks, claims, proposals, scores. The position is the number that observation IDs cite |
| `plans`, `sql` | Executed plans and SQL text, by file name |
| `agents` | Agent files by name, including `model_calls`, `trace` and dry-run reports |

**Not carried:** transcripts, server logs, `evidence.json` and `reproduce.sh`. The adapter reads none of them.

**Second judge:** Saleor's own test results are not stored in run directories, so they are not in the document. A `PASS` here is the verdict of this project's runner only.

## What is checked

Unknown values stay unknown: an absent or null scope field is never filled in. v0 records stay v0, and the adapter derives their scope by its existing rules.

| Area | Refused |
|---|---|
| Text | Invalid JSON, repeated keys, non-finite numbers, broken Unicode, more than 64 MiB or 100 levels |
| Identity | Records, attempts, claims, evidence or a trace that name another run |
| Attempts | Repeated numbers, or a check, result or summary for an attempt that never started |
| Checks | A v1 check not executed by the runner, an ID that does not match its attempt, name and position, or an outcome that contradicts its status |
| Claims | A runner provenance, a pass or fail of its own, or a repeated ID |
| Summary | Counts, failed checks, plans or verdicts that disagree with the events, or a `PASS` with a failure in the final attempt |
| Names | Anything other than a plain file name from the allowed pattern |

A claim may cite an ID from its own run that matches no check. It is kept and shown as unresolved, as for local runs.

## Limits

- **Consistency is not authenticity.** There is no signature. A carefully invented document passes, so trust the sender, not the check.
- **Export does not sanitize.** Machine paths, trace links and model text are copied as recorded. Review a document before sharing it.
- **Imports are fixtures.** They are written under `<root>/examples/`, which the adapter labels `fixture`, and evidence retrieval for agents skips fixtures. Do not move them into `runs/`.
- **Nothing is replaced.** An existing directory, a committed example's name, or an ID already in the store stops the import.
- **Needs a checkout.** The schema is read from `docs/contracts/`, which an installed wheel does not include.
