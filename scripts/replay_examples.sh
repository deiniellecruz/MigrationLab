#!/usr/bin/env bash
# Replay the recorded runs in examples/, and nothing else, at http://127.0.0.1:8765/.
#
# Plain `migproto ui` also loads runs/ and writes data/memory.sqlite. This wrapper uses an empty
# runs directory and a throwaway store, with no model or tracing settings. It never installs
# anything.
set -euo pipefail

usage() {
  echo "usage: scripts/replay_examples.sh [--port PORT]   (1 to 65535, default 8765)" >&2
  exit 2
}

port=8765
if (( $# )); then
  [[ $# -eq 2 && "$1" == --port && "$2" =~ ^[1-9][0-9]{0,4}$ ]] || usage
  port="$2"
  (( port <= 65535 )) || usage
fi

# PYTHONPATH and PYTHONHOME could make this checkout run another copy of migproto.
unset MIGPROTO_LLM_BASE_URL MIGPROTO_LLM_MODEL MIGPROTO_LLM_API_KEY \
      LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY PYTHONPATH PYTHONHOME

root="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd -- "$root"
if [[ ! -x .venv/bin/migproto ]]; then
  echo "No environment in $root. Install it once, from that directory:" >&2
  echo "  env -u UV_PROJECT_ENVIRONMENT uv sync --locked" >&2
  exit 1
fi

tmp="$(mktemp -d "${TMPDIR:-/tmp}/migproto-replay.XXXXXXXX")" || exit 1
[[ -n "$tmp" && -d "$tmp" ]] || exit 1

server=""
cleanup() {
  trap '' INT TERM HUP
  if [[ -n "$server" ]]; then
    kill -TERM "$server" 2>/dev/null || true
    wait "$server" 2>/dev/null || true
  fi
  rm -rf -- "$tmp"   # only the directory created above
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

mkdir -- "$tmp/runs"
# In the background, so that a signal sent to this script alone also stops the server. The CLI
# is called directly: `uv run` would also obey UV_PROJECT and could run another checkout.
PYTHONDONTWRITEBYTECODE=1 .venv/bin/migproto ui \
  --host 127.0.0.1 --port "$port" \
  --db "$tmp/evidence.sqlite" --runs "$tmp/runs" &
server=$!
wait "$server"
