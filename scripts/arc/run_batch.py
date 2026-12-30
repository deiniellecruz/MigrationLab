"""Run a batch of reviews against vLLM on a Slurm cluster node, from the runner machine.

Usage (while scripts/arc/serve_qwen.sh runs inside your Slurm allocation on NODE):
  uv run python scripts/arc/run_batch.py --node "$NODE" --login "$LOGIN_ALIAS" \\
      --serving-dir <dir with serving.env and endpoint.key> --until 14:30 \\
      --topologies single,swarm --scenarios rename-note --runs 1 --workers 2

Holds the SSH tunnel through the login node (which only forwards traffic), then runs the
reviews with the batch logic of scripts/brev/supervise.py in its local mode. It never starts,
stops or contacts a Brev instance, and never submits or cancels a Slurm job. No review starts
after --until. Output: runs/arc-batch-<ts>/ with the same runs.jsonl format.
"""

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "brev"))
from supervise import Supervisor  # noqa: E402


class ArcBatch(Supervisor):
    def __init__(self, a):
        # The parent only does its instance work when local_url is unset.
        a.local_url = f"http://127.0.0.1:{a.port}/v1"
        a.instance = a.instance_type = a.env_file = None
        a.rate, a.stop_usd, a.proposals, a.ready_timeout = 0.0, float("inf"), "llm", 900
        self.a, self.tunnel, self.stopping = a, None, False
        self.started = dt.datetime.now().astimezone()
        self.dir = ROOT / "runs" / f"arc-batch-{dt.datetime.now():%Y%m%d-%H%M%S}"
        self.dir.mkdir(parents=True)
        self.log_path = self.dir / "supervisor.log"
        self.env = {k: v for k, v in os.environ.items()
                    if k != "UV_PROJECT_ENVIRONMENT" and not k.startswith("LANGFUSE_")}
        serving = (a.serving_dir / "serving.env").read_text()
        (self.dir / "serving.env").write_text(serving)
        self.env.update(line.split("=", 1) for line in serving.splitlines() if "=" in line)
        self.env["MIGPROTO_LLM_BASE_URL"] = a.local_url
        self.env["MIGPROTO_LLM_API_KEY"] = (a.serving_dir / "endpoint.key").read_text().strip()

    def _tunnel_loop(self):
        cmd = ["ssh", "-N", "-J", self.a.login, "-L", f"127.0.0.1:{self.a.port}:127.0.0.1:8000",
               "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
               "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=4",
               "-o", "StrictHostKeyChecking=accept-new",
               "-o", f"UserKnownHostsFile={self.a.serving_dir / 'known_hosts'}",
               "-i", self.a.identity, f"{self.a.user}@{self.a.node}"]
        while not self.stopping:
            self.tunnel = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.PIPE, text=True)
            err = self.tunnel.communicate()[1]
            if not self.stopping:
                self.log("WARN", f"tunnel exited: {err.strip()[-200:]}; restarting in 10 s")
                time.sleep(10)

    def healthy(self) -> bool:
        request = urllib.request.Request(
            self.a.local_url + "/models",
            headers={"Authorization": f"Bearer {self.env['MIGPROTO_LLM_API_KEY']}"})
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                return self.env["MIGPROTO_LLM_MODEL"] in [m["id"] for m in json.load(r)["data"]]
        except Exception:
            return False

    def may_start(self) -> bool:
        if dt.datetime.now() >= self.a.until:
            self.log("WARN", f"past {self.a.until:%H:%M}; not starting more runs")
            return False
        return super().may_start()

    def main(self) -> int:
        threading.Thread(target=self._tunnel_loop, daemon=True).start()
        self.log("INFO", f"batch dir {self.dir}; node {self.a.node}; no new review after "
                 f"{self.a.until:%H:%M}; settings " + json.dumps(
                     {k: v for k, v in self.env.items() if k.startswith("MIGPROTO_")
                      and k != "MIGPROTO_LLM_API_KEY"}))
        return super().main()


def parse(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--node", required=True)
    p.add_argument("--login", required=True, help="ssh host alias of the cluster login node")
    p.add_argument("--serving-dir", required=True, type=Path)
    p.add_argument("--until", required=True, help="HH:MM (next occurrence); last start time")
    p.add_argument("--port", type=int, default=18000)
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--first-worker", type=int, default=0)
    p.add_argument("--topologies", default="single,swarm")
    p.add_argument("--scenarios", default="rename-note")
    p.add_argument("--max-revisions", type=int, default=5)
    p.add_argument("--max-calls", type=int, default=40)
    p.add_argument("--max-tokens", type=int, default=450_000)
    p.add_argument("--max-wall", type=float, default=3000)
    a = p.parse_args(argv)
    a.topologies = [t for t in a.topologies.split(",") if t]
    a.scenarios = [s for s in a.scenarios.split(",") if s]
    now = dt.datetime.now()
    hour, minute = map(int, a.until.split(":"))
    a.until = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if a.until <= now:
        a.until += dt.timedelta(days=1)
    # The compute node is not in ~/.ssh/config: reuse the login alias's user and key.
    conf = dict(line.split(" ", 1) for line in subprocess.run(
        ["ssh", "-G", a.login], capture_output=True, text=True, check=True).stdout.splitlines()
        if " " in line)
    a.user, a.identity = conf["user"], os.path.expanduser(conf["identityfile"])
    return a


if __name__ == "__main__":
    sys.exit(ArcBatch(parse()).main())
