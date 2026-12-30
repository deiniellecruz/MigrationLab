"""scripts/replay_examples.sh shows only the committed fixtures and calls no model.

Every test runs the real script in a temporary copy of the checkout, so the user's runs/ and
data/ are never read or written. The model and Langfuse endpoints are a local recorder.
"""

import contextlib
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from migproto.memory import store
from migproto.ui.server import LocalHTTPServer

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the launcher is a bash script")

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = {"unsafe-rename", "scripted-sync-failure", "scripted-staged-success",
            "live-ordering-revision", "agent-repair-move-columns"}
PRIVATE_RUN = "20260101-010101-private"
STORED_RUN = "20260102-020202-stored"
MARKER = b"<!-- served from the temporary copy -->"
INSTALL = "env -u UV_PROJECT_ENVIRONMENT uv sync --locked"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------- the temporary checkout ----------

def make_copy(dest: Path, *, venv=True, private=False) -> Path:
    """The files the launcher needs, plus an environment that imports migproto from here."""
    ignore = shutil.ignore_patterns("__pycache__")
    shutil.copytree(ROOT / "migproto", dest / "migproto", ignore=ignore)
    shutil.copytree(ROOT / "examples", dest / "examples", ignore=ignore)
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copy2(ROOT / name, dest / name)
    (dest / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "replay_examples.sh", dest / "scripts")
    with (dest / "migproto" / "ui" / "static" / "index.html").open("ab") as page:
        page.write(MARKER)
    if venv:
        make_venv(dest)
    if private:
        shutil.copytree(ROOT / "examples" / "unsafe-rename", dest / "runs" / PRIVATE_RUN)
        stored = dest / "stored" / STORED_RUN
        shutil.copytree(ROOT / "examples" / "unsafe-rename", stored)
        with contextlib.closing(store.connect(dest / "data" / "memory.sqlite")) as conn:
            store.ingest(conn, stored)
            conn.commit()
        shutil.rmtree(dest / "stored")
    return dest


def make_venv(dest: Path) -> None:
    """Offline stand-in for `uv sync`: the copy comes first, dependencies from this one.

    Python does not process .pth files found through another .pth file, so the editable
    install that points at the original checkout has no effect here.
    """
    site = next(Path(p) for p in sys.path if p.endswith("site-packages"))
    venv = dest / ".venv"
    packages = venv / "lib" / site.parent.name / "site-packages"
    packages.mkdir(parents=True)
    (packages / "copy.pth").write_text(f"{dest}\n{site}\n")
    (venv / "bin").mkdir()
    base = Path(sys.executable).resolve()
    (venv / "pyvenv.cfg").write_text(f"home = {base.parent}\n")
    (venv / "bin" / "python").symlink_to(base)
    entry = venv / "bin" / "migproto"
    entry.write_text(f"#!{venv}/bin/python\nimport sys\nfrom migproto.cli import main\n"
                     "sys.exit(main())\n")
    entry.chmod(0o755)


def tree(path: Path) -> dict:
    """Every file under `path` by hash; None when the path does not exist."""
    if not path.exists():
        return None
    return {str(p.relative_to(path)): hashlib.sha256(p.read_bytes()).hexdigest()
            if p.is_file() else "dir" for p in sorted(path.rglob("*"))}


# ---------- processes and HTTP ----------

@contextlib.contextmanager
def recorder():
    """Loopback stand-in for the model and Langfuse. Records each path and answers 500."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(self.path)
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST

        def log_message(self, *args):
            pass

    httpd = LocalHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", seen
    finally:
        httpd.shutdown()
        httpd.server_close()


def environment(tmp: Path, endpoint="http://127.0.0.1:9") -> dict:
    """Nothing from the developer's shell: fake keys, loopback endpoints, no proxies."""
    for name in ("home", "tmp"):
        (tmp / name).mkdir(exist_ok=True)
    return {"PATH": "/usr/bin:/bin", "HOME": str(tmp / "home"), "TMPDIR": str(tmp / "tmp"),
            "NO_PROXY": "*", "no_proxy": "*", "PYTHONDONTWRITEBYTECODE": "1",
            "MIGPROTO_LLM_BASE_URL": endpoint + "/v1", "MIGPROTO_LLM_MODEL": "fake-model",
            "MIGPROTO_LLM_API_KEY": "fake-key", "LANGFUSE_BASE_URL": endpoint,
            "LANGFUSE_PUBLIC_KEY": "pk-lf-fake", "LANGFUSE_SECRET_KEY": "sk-lf-fake"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def listening(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_until(condition, seconds=20) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return bool(condition())


@contextlib.contextmanager
def running(argv, copy: Path, env: dict, port: int):
    """Start `argv` in its own process group and yield it once the port answers."""
    log = copy.parent / f"server-{port}.log"
    with log.open("wb") as out:
        # A shell cannot trap a signal it inherited as ignored, so restore SIGINT first.
        proc = subprocess.Popen(
            [str(a) for a in argv], cwd=copy.parent, env=env, stdin=subprocess.DEVNULL,
            stdout=out, stderr=out, start_new_session=True,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    try:
        wait_until(lambda: listening(port) or proc.poll() is not None)
        assert proc.poll() is None and listening(port), log.read_text()
        yield proc
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def launcher(copy: Path, port: int):
    return [copy / "scripts" / "replay_examples.sh", "--port", port]


def request(port: int, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with OPENER.open(req, timeout=60) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def get_json(port: int, path: str):
    status, body = request(port, path)
    assert status == 200, body
    return json.loads(body)


def run_ids(port: int) -> list:
    return sorted(r["run_id"] for r in get_json(port, "/api/runs")["runs"])


# ---------- plain `migproto ui`, without the launcher ----------

def test_control_plain_ui_shows_private_data(tmp_path):
    copy = make_copy(tmp_path / "copy", private=True)
    before = tree(copy / "data")
    port = free_port()
    with recorder() as (endpoint, seen):
        argv = [copy / ".venv" / "bin" / "migproto", "ui", "--port", port]
        with running(argv, copy, environment(tmp_path, endpoint), port):
            assert MARKER in request(port, "/")[1]
            assert {PRIVATE_RUN, STORED_RUN} < set(run_ids(port))
    assert tree(copy / "data") != before


# ---------- the launcher ----------

@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    """One launcher over a copy that holds a private run and a store."""
    tmp = tmp_path_factory.mktemp("replay")
    copy = make_copy(tmp / "copy", private=True)
    # Another checkout on PYTHONPATH must not replace this one's code.
    (tmp / "other" / "migproto").mkdir(parents=True)
    (tmp / "other" / "migproto" / "__init__.py").write_text("raise SystemExit('wrong copy')\n")
    before = {name: tree(copy / name) for name in ("runs", "data")}
    port = free_port()
    with recorder() as (endpoint, seen):
        env = {**environment(tmp, endpoint), "PYTHONPATH": str(tmp / "other")}
        with running(launcher(copy, port), copy, env, port):
            yield {"port": port, "copy": copy, "tmp": tmp, "seen": seen, "before": before}


def test_server_runs_the_code_of_its_own_checkout(replay):
    assert MARKER in request(replay["port"], "/")[1]


def test_only_the_committed_fixtures_are_listed(replay):
    assert run_ids(replay["port"]) == sorted(FIXTURES)


def test_existing_runs_and_store_are_unchanged(replay):
    run_ids(replay["port"])
    for name, before in replay["before"].items():
        assert before and tree(replay["copy"] / name) == before


def test_nothing_is_accepted_or_sent(replay):
    assert request(replay["port"], "/api/review", {"mode": "scripted"})[0] == 501
    assert replay["seen"] == []
    (temporary,) = (replay["tmp"] / "tmp").iterdir()
    assert list((temporary / "runs").iterdir()) == []


@pytest.mark.parametrize("send,sig", [
    (os.killpg, signal.SIGINT), (os.killpg, signal.SIGTERM),
    (os.kill, signal.SIGTERM), (os.kill, signal.SIGHUP),
], ids=["group-SIGINT", "group-SIGTERM", "script-SIGTERM", "script-SIGHUP"])
def test_signal_stops_the_server_and_removes_only_its_directory(tmp_path, send, sig):
    copy = make_copy(tmp_path / "copy")
    env = environment(tmp_path)
    other = tmp_path / "tmp" / "migproto-replay.another"
    other.mkdir()
    port = free_port()
    with running(launcher(copy, port), copy, env, port) as proc:
        assert run_ids(port) == sorted(FIXTURES)
        assert len(list((tmp_path / "tmp").iterdir())) == 2
        send(proc.pid, sig)
        assert proc.wait(timeout=20) == 128 + sig
        assert not group_alive(proc.pid)
        assert not listening(port)
    assert list((tmp_path / "tmp").iterdir()) == [other]
    # A missing store and a missing runs/ stay missing.
    assert not (copy / "data").exists() and not (copy / "runs").exists()


def run_to_exit(copy: Path, env: dict, *args):
    return subprocess.run([copy / "scripts" / "replay_examples.sh", *map(str, args)],
                          cwd=copy.parent, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("kind", ["missing", "file"])
def test_unusable_tmpdir_starts_nothing(tmp_path, kind):
    copy = make_copy(tmp_path / "copy")
    env = environment(tmp_path)
    unusable = tmp_path / "unusable"
    if kind == "file":
        unusable.write_text("")
    # Records any start of the CLI, so a server that came and went would also be seen.
    started = tmp_path / "started"
    entry = copy / ".venv" / "bin" / "migproto"
    entry.write_text(f"#!/bin/sh\necho started > {started}\n")
    port = free_port()
    result = run_to_exit(copy, {**env, "TMPDIR": str(unusable)}, "--port", port)
    assert result.returncode != 0 and "mktemp" in result.stderr
    assert not started.exists() and not listening(port)
    assert not (copy / "data").exists() and not (copy / "runs").exists()


def test_port_in_use_fails_and_cleans_up(tmp_path):
    copy = make_copy(tmp_path / "copy")
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        result = run_to_exit(copy, environment(tmp_path), "--port", taken.getsockname()[1])
    assert result.returncode != 0 and "Address already in use" in result.stderr
    assert list((tmp_path / "tmp").iterdir()) == []


@pytest.mark.parametrize("args", [
    ["--port"], ["--port", ""], ["--port", "0"], ["--port", "65536"], ["--port", "-1"],
    ["--port", "80a"], ["--port", "8765.0"], ["--port", "99999999999999999999"],
    ["--port", "8765", "--port", "8766"], ["--db", "x.sqlite"], ["--runs", "runs"],
    ["--host", "0.0.0.0"], ["8765"], ["--port", "8765", "extra"],
], ids=" ".join)
def test_other_arguments_are_rejected_before_anything_is_created(tmp_path, args):
    # No environment in the copy: arguments are checked before it is looked for.
    copy = make_copy(tmp_path / "copy", venv=False)
    before = tree(copy)
    result = run_to_exit(copy, environment(tmp_path), *args)
    assert result.returncode == 2 and "usage:" in result.stderr
    assert list((tmp_path / "tmp").iterdir()) == [] and tree(copy) == before


def test_missing_environment_prints_the_install_command_and_installs_nothing(tmp_path):
    copy = make_copy(tmp_path / "copy", venv=False)
    before = tree(copy)
    result = run_to_exit(copy, environment(tmp_path))
    assert result.returncode == 1 and INSTALL in result.stderr
    assert list((tmp_path / "tmp").iterdir()) == [] and tree(copy) == before
