#!/usr/bin/env bash
# Submit on the cluster login node: sbatch migrationlab-logs/serve_qwen.sbatch
# Serves Qwen through serve_qwen.sh until the reviews are done (scancel), the time limit is
# reached, or nobody has used the model for IDLE_MIN minutes, so a dropped VPN or a crashed
# runner machine does not keep the GPU for hours.
#SBATCH --job-name=migrationlab
#SBATCH --partition=rtx6000
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --time=08:00:00
#SBATCH --output=migrationlab-logs/serve-%j.out
set -uo pipefail
OUT=${OUT:-$HOME/migrationlab-logs}
PORT=${PORT:-8000}
IDLE_MIN=${IDLE_MIN:-45}

bash "$OUT/serve_qwen.sh" &
SERVER=$!
trap 'kill $SERVER 2>/dev/null; wait $SERVER 2>/dev/null; exit' TERM INT

used() {   # requests finished so far; empty while the server is starting
  curl -sf -m 10 "http://127.0.0.1:$PORT/metrics" |
    awk '/^vllm:(request_success_total|num_requests_running)/ {n += $NF} END {if (NR) print n}'
}
last="" idle=0
while kill -0 $SERVER 2>/dev/null; do
  sleep 60 & wait $!
  now=$(used)
  if [ "$now" = "$last" ]; then idle=$((idle + 1)); else idle=0; last=$now; fi
  if [ "$idle" -ge "$IDLE_MIN" ]; then
    echo "$(date '+%F %T') no requests for $IDLE_MIN minutes: stopping"
    kill $SERVER
    break
  fi
done
wait $SERVER
