#!/usr/bin/env bash
# Model-free quickstart: the existing migproto commands, in order, stopping at the first failure.
# Needs Linux, Docker with Compose, git, uv, libmagic and a C compiler. See docs/guides/quickstart.md.
set -euo pipefail

if (($#)); then
  echo "usage: bash scripts/quickstart.sh   (takes no arguments)" >&2
  exit 2
fi

# Keep only what the tools need. This drops model endpoints, API keys, tracing keys, MIGPROTO_*
# switches, and uv settings that could point this project at Saleor's virtual environment.
for name in $(compgen -e); do
  case "$name" in
    PATH | HOME | USER | LOGNAME | SHELL | TERM | TMPDIR | LANG | LC_* | XDG_* | DOCKER_*) ;;
    HTTP_PROXY | HTTPS_PROXY | NO_PROXY | ALL_PROXY) ;;
    http_proxy | https_proxy | no_proxy | all_proxy) ;;
    SSL_CERT_FILE | SSL_CERT_DIR | UV_CACHE_DIR | LD_LIBRARY_PATH) ;;
    *) unset "$name" 2>/dev/null || true ;;
  esac
done

script="${BASH_SOURCE[0]}"
[[ "$script" == */* ]] || script="./$script"
root="$(CDPATH='' cd -- "${script%/*}/.." && pwd -P)"
cd -- "$root"

export COMPOSE_FILE="$root/docker-compose.yml"   # ignore override files
export COMPOSE_DISABLE_ENV_FILE=1                # do not read .env
export GIT_TERMINAL_PROMPT=0                     # the Saleor clone is public; never ask to log in

for tool in docker git uv; do
  if ! command -v "$tool" >/dev/null; then
    echo "quickstart: '$tool' is not installed or not on PATH" >&2
    exit 1
  fi
done
if ! error="$(docker info 2>&1 >/dev/null)"; then
  printf '%s\n' "$error" >&2
  echo "quickstart: Docker is not reachable (see its message above). Start it, or check that" >&2
  echo "your user may use it, then run this again" >&2
  exit 1
fi
if ! error="$(docker compose version 2>&1 >/dev/null)"; then
  printf '%s\n' "$error" >&2
  echo "quickstart: the Docker Compose plugin is missing" >&2
  exit 1
fi

step() { printf '\n==> %s\n' "$*"; }
run() { uv run --no-sync --no-env-file "$@"; }

step "Install the locked Python environment"
uv sync --locked

step "Start Postgres and Valkey, fetch Saleor and build both versions"
run migproto setup

# baseline drops and rebuilds a seed database that is not the standard one (for example an Olist
# seed). Refuse instead: replacing it should be a deliberate choice.
step "Check that no different seed database would be replaced"
if ! run python -c '
import sys
from migproto.apps.saleor import baseline
from migproto.databases.postgresql import db
from migproto.core.config import SEED_DB
sys.exit(3 if db.exists(SEED_DB) and not baseline.seed_ready() else 0)
'; then
  echo "quickstart: stopped before baseline. If the check did not crash above, a different or" >&2
  echo "incomplete migproto_seed database exists. To replace it on purpose, run:" >&2
  echo "  uv run migproto baseline --rebuild-seed --skip-pytest" >&2
  exit 1
fi

step "Seed the test data and check the old app (mostly silent for a few minutes)"
run migproto baseline --skip-pytest

step "Run the prepared plans: the first should FAIL, the revision should PASS"
run migproto agent-loop --proposals scripted

step "Done. The records are in the newest directories under runs/. No model was called."
