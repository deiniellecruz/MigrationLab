"""Exercise the offline CLI on a temporary checkout without requiring Bash."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import pytest

from migproto.cli import main
from migproto.memory import store

ROOT = Path(__file__).resolve().parents[2]
OPENER = build_opener(ProxyHandler({}))


@pytest.mark.parametrize("args", [
    ["--port"], ["--port", "0"], ["--port", "-1"], ["--port", "65536"], ["--port", "87a5"],
    ["--port", "8765", "--port", "8766"], ["--host", "0.0.0.0"], ["--db", "private.sqlite"],
    ["--runs", "runs"], ["--por", "8765"],
])
def test_replay_rejects_invalid_options(args):
    with pytest.raises(SystemExit) as exc:
        main(["replay", *args])
    assert exc.value.code == 2


def test_replay_serves_only_fixtures_and_cleans_up(tmp_path):
    repo = tmp_path / "checkout"
    shutil.copytree(ROOT / "migproto", repo / "migproto",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "examples", repo / "examples",
                    ignore=shutil.ignore_patterns(".venv"))
    private = repo / "runs" / "private-run"
    shutil.copytree(repo / "examples" / "unsafe-rename", private)
    db = repo / "data" / "memory.sqlite"
    with closing(store.connect(db)) as conn:
        store.ingest(conn, private)
        conn.commit()
    before = {path: path.read_bytes() for path in repo.rglob("*") if path.is_file()}
    temp = tmp_path / "temp"
    temp.mkdir()

    # Fail on any attempted live import. Simulate Ctrl+C with a Python interrupt
    # from stdin so the same shutdown path is exercised without POSIX signals.
    entry = """
import _thread
import runpy
import sys
import threading

class RejectLiveImports:
    def find_spec(self, name, *args):
        if name.startswith(("migproto.agents", "langfuse")):
            raise AssertionError(name)

sys.meta_path.insert(0, RejectLiveImports())

def interrupt():
    sys.stdin.readline()
    _thread.interrupt_main()

threading.Thread(target=interrupt, daemon=True).start()
runpy.run_module("migproto.cli", run_name="__main__")
"""
    env = {
        **os.environ,
        "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp),
        "MIGPROTO_LLM_MODEL": "fake-model", "MIGPROTO_LLM_API_KEY": "fake-key",
        "MIGPROTO_LLM_BASE_URL": "http://127.0.0.1:9/v1",
        "LANGFUSE_PUBLIC_KEY": "pk-lf-fake", "LANGFUSE_SECRET_KEY": "sk-lf-fake",
        "LANGFUSE_BASE_URL": "http://127.0.0.1:9",
    }
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    def request(path):
        url = f"http://127.0.0.1:{port}{path}"
        with OPENER.open(url, timeout=5) as response:
            return response.read()

    log = tmp_path / "replay.log"
    with log.open("w", encoding="utf-8") as output, subprocess.Popen(
        [sys.executable, "-E", "-B", "-c", entry, "replay", "--port", str(port)],
        cwd=repo, env=env, stdin=subprocess.PIPE, stdout=output, stderr=output,
    ) as proc:
        try:
            deadline = time.monotonic() + 15
            while proc.poll() is None and time.monotonic() < deadline:
                if f"http://127.0.0.1:{port}/" in log.read_text():
                    break
                time.sleep(0.02)
            assert proc.poll() is None and f"http://127.0.0.1:{port}/" in log.read_text()
            assert request("/") == before[repo / "migproto" / "ui" / "static" / "index.html"]
            runs = json.loads(request("/api/runs"))
            assert {run["run_id"] for run in runs["runs"]} == {
                "agent-repair-move-columns", "live-ordering-revision", "scripted-staged-success",
                "scripted-sync-failure", "unsafe-rename",
            }
            proc.stdin.write(b"\n")
            proc.stdin.flush()
            assert proc.wait(timeout=10) == 0, log.read_text()
        finally:
            if proc.poll() is None:
                proc.kill()
    assert list(temp.iterdir()) == []
    assert {path: path.read_bytes() for path in repo.rglob("*") if path.is_file()} == before
