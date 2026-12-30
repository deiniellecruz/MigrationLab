#!/usr/bin/env bash
# Runs ON a cluster GPU node, inside a Slurm allocation (never on the login node).
#
# Serves Qwen3.8-27B-FP8 (27.8B parameters, within the 33B limit) with vLLM on 127.0.0.1 only.
# Reach it from the runner machine through an SSH tunnel; see docs/guides/serving-arc.md.
# Everything it reads and writes is under one BeeGFS folder, plus the log in the home folder.
# It ends with the allocation, or with Ctrl-C.
set -euo pipefail
umask 077

B=${MIGRATIONLAB_DIR:-/mnt/beegfs/$USER/migrationlab}
MODEL_DIR=$B/models/Qwen3.8-27B-FP8
REVISION=$(cat "$MODEL_DIR.revision")
SERVED_NAME=${SERVED_NAME:-qwen3.8-27b}
PORT=${PORT:-8000}
OUT=${OUT:-$HOME/migrationlab-logs}
[ -n "${SLURM_JOB_ID:-}" ] || { echo "run this inside a Slurm allocation" >&2; exit 1; }
mkdir -p "$OUT"

export HF_HOME=$B/cache/hf XDG_CACHE_HOME=$B/cache XDG_CONFIG_HOME=$B/cache/config
export TMPDIR=$B/tmp VLLM_CACHE_ROOT=$B/cache/vllm TRITON_CACHE_DIR=$B/cache/triton
export HF_HUB_OFFLINE=1 VLLM_NO_USAGE_STATS=1 PYTHONNOUSERSITE=1
export PATH="$B/venv/bin:$PATH"

# Other cluster users could share the node, so the endpoint needs a key even on loopback.
KEY_FILE=$OUT/endpoint.key
[ -s "$KEY_FILE" ] || head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$KEY_FILE"
VLLM_API_KEY=$(cat "$KEY_FILE"); export VLLM_API_KEY

FLAGS=(
  --served-model-name "$SERVED_NAME"
  --host 127.0.0.1 --port "$PORT"
  --max-model-len "${MAX_MODEL_LEN:-131072}" --max-num-seqs "${MAX_NUM_SEQS:-32}"
  --gpu-memory-utilization 0.90
  --reasoning-parser qwen3
  --enable-prefix-caching --enable-prompt-tokens-details
  --language-model-only
)
# shellcheck disable=SC2206
# Draft tokens from the checkpoint's own MTP layer (no second model). 5 is the vLLM recipe's value
# for this model on this GPU. MTP_TOKENS=0 turns it off.
MTP_TOKENS=${MTP_TOKENS:-5}
[ "$MTP_TOKENS" -gt 0 ] && FLAGS+=(
  --speculative-config "{\"method\":\"mtp\",\"num_speculative_tokens\":$MTP_TOKENS}")
# The thinking limit closes with the parser's own "</think>", one token. A closing sentence broke it
# (docs/guides/serving-arc.md): vLLM 0.27.1 ends the thinking only on the whole text, which draft tokens
# garble, and the JSON grammar refuses anything after "</think>".
[ -n "${EXTRA_FLAGS:-}" ] && FLAGS+=($EXTRA_FLAGS)

GPU=$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)
DRIVER=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1)
VERSION=$(python -c "import importlib.metadata as m; print(m.version('vllm'))")
{
  echo "MIGPROTO_LLM_MODEL=$SERVED_NAME"
  echo "MIGPROTO_LLM_REVISION=Qwen/Qwen3.8-27B-FP8@$REVISION"
  echo "MIGPROTO_SERVING_BACKEND=vllm"
  echo "MIGPROTO_SERVING_VERSION=$VERSION"
  echo "MIGPROTO_SERVING_FLAGS=${FLAGS[*]}"
  echo "MIGPROTO_SERVING_HARDWARE=$GPU (Slurm cluster)"
  echo "MIGPROTO_SERVING_DRIVER=$DRIVER"
  echo "MIGPROTO_PREFIX_CACHING=true"
  echo "MIGPROTO_REASONING_PARSER=qwen3"
} > "$OUT/serving.env"

echo "node $(hostname) job $SLURM_JOB_ID: serving $SERVED_NAME on 127.0.0.1:$PORT"
exec vllm serve "$MODEL_DIR" "${FLAGS[@]}"
