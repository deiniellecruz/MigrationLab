"""scripts/arc/phase9.py: the saved opening is served once, and any mismatch sends no generation.
The last tests run the driver end to end into the scorer, with every service replaced."""

from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
import requests

from migproto import runner_api
from migproto.runner import staged
from migproto.agents import loop
from migproto.agents.client import llm as llm_module
from migproto.agents.prompts import roles
from migproto.agents.client.budget import ReviewBudget
from migproto.core import lock
from migproto.core.runlog import RunLog

from agent_fakes import Response
from agent_fakes import fake_runner as _runner
from agent_fakes import rename_plan as _plan
from sql_retry_helpers import FIXED
from sql_retry_helpers import broken_plan as _broken

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "arc" / "phase9.py"
sys.path.insert(0, str(ROOT / "scripts" / "evaluation"))
import score_phase9 as scorer  # noqa: E402

phase9 = scorer.driver

URL = "http://127.0.0.1:9/v1"
LATER = "LATER-REPLY-MARKER"


def _reply(value):
    r = Response(value if isinstance(value, str) else json.dumps(value),
                 usage={"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10})
    r._body["choices"][0]["finish_reason"] = "stop"
    return r


class Server:
    def __init__(self, *replies, count=7):
        self.replies, self.count, self.generations = iter(replies), count, []

    def __call__(self, url, **kwargs):
        if url.endswith("/tokenize"):
            r = Response()
            r._body = {"count": self.count}
            return r
        self.generations.append(deepcopy(kwargs["json"]))
        return next(self.replies)

    @property
    def schemas(self):
        return [g["response_format"]["json_schema"]["name"] for g in self.generations]


@pytest.fixture
def review(monkeypatch, tmp_path):
    monkeypatch.setenv("MIGPROTO_LLM_MAX_COMPLETION_TOKENS", "50")
    monkeypatch.setenv("MIGPROTO_LOCK_PATH", str(tmp_path / "lock"))
    monkeypatch.setattr(loop, "DRY_RUN_FIXES", 1)
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", False)
    monkeypatch.setattr(roles, "gather_hits", lambda: [])
    monkeypatch.setattr(runner_api, "dry_run", lambda *_: {
        "flags": [], "first_error": None, "probes": [], "stages": []})

    def run(transport, calls=5):
        monkeypatch.setattr(staged, "run", _runner((0,))[1])
        log = RunLog("phase9", root=tmp_path)
        if isinstance(transport, phase9.Replay):
            transport.attach(log)
            installed = transport.installed()
        else:
            installed = patch.object(llm_module, "requests", SimpleNamespace(
                post=transport, RequestException=requests.RequestException))
        client = llm_module.LLM(URL, model="test", budget=ReviewBudget(max_model_calls=calls))
        with installed:
            return loop.run_review(log, "llm", llm=client, topology="solo"), log

    return run


@pytest.fixture
def source(review):
    """Recorded by the real controller, with a second eligible reply that must never be used."""
    second = _broken()
    second["plan_id"] = LATER
    _, log = review(Server(_reply(_broken()), _reply(second), _reply(_plan(LATER))))
    return phase9.load_source(log.dir)


@pytest.mark.parametrize("arm, fix, schema", [
    ("A", _plan("fixed"), "migration_plan"), ("B", {"sql": FIXED}, "solo_sql_repair")])
def test_only_the_retry_reaches_the_server(monkeypatch, review, source, arm, fix, schema):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", arm == "B")
    server = Server(_reply(fix))
    replay = phase9.Replay(source, arm, URL, forward=server)
    result, log = review(replay)
    assert result["verdict"] == "PASS"
    assert server.schemas == [schema]
    assert result["agent_totals"]["model_calls"] == 2
    assert result["agent_totals"]["total_tokens"] == 20   # the opening is charged as recorded
    report = replay.report()
    assert [c["provenance"] for c in report["calls"]] == ["frozen", "live"]
    assert (report["frozen_tokens_charged"], report["live_tokens"]) == (10, 10)
    assert LATER not in repr(source) + json.dumps(server.generations) + json.dumps(report)
    events = [json.loads(e) for e in (log.dir / "events.jsonl").read_text().splitlines()]
    played, = [e for e in events if e["kind"] == "frozen_opening"]
    assert played["reply_sha256"] == report["fingerprint"]["reply_sha256"]


def test_sql_retry_is_offered_once_even_if_a_later_draft_is_eligible(monkeypatch, review, source):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", True)
    server = Server(_reply("not JSON"), _reply(_broken()))
    review(phase9.Replay(source, "B", URL, forward=server))
    assert server.schemas == ["solo_sql_repair", "migration_plan"]


@pytest.mark.parametrize("case", [
    "messages", "model", "wrong arm", "failure context", "diagnosis", "prompt count",
    "validation error", "approval"])
def test_mismatch_sends_no_generation_and_stays_refused(monkeypatch, review, source, case):
    server, approved = Server(count=8 if case == "prompt count" else 7), None
    if case == "messages":
        source = replace(source, messages=[source.messages[0], {"role": "user", "content": "x"}])
    if case == "model":
        source = replace(source, config={**source.config, "model": "other"})
    if case == "wrong arm":
        monkeypatch.setattr(loop, "SOLO_SQL_RETRY", True)
    if case == "failure context":
        monkeypatch.setattr(loop, "SOLO_FAILURE_CONTEXT", True)
    if case == "diagnosis":
        monkeypatch.setattr(runner_api, "DRY_RUN_DIAGNOSE", True)
    if case == "validation error":
        source = replace(source, error="another error")
    if case == "approval":
        approved = {"reply_sha256": "0"}
    replay = phase9.Replay(source, "A", URL, forward=server, approved=approved)
    with pytest.raises(phase9.Refused):
        review(replay)
    assert replay.refused and not server.generations
    with pytest.raises(phase9.Refused):
        replay.post(replay.chat_url, json={})
    assert not server.generations


def test_changed_payload_or_url_is_refused(review, source):
    for url, payload in ((f"{URL}/completions", {}), (f"{URL}/chat/completions", {})):
        server = Server()
        replay = phase9.Replay(source, "A", URL, forward=server)
        replay.config = source.config
        with pytest.raises(phase9.Refused):
            replay.post(url, json=payload)
        assert not server.generations


@pytest.mark.parametrize("arm", ["A", "B"])
def test_offline_stops_at_the_retry_without_any_request(monkeypatch, review, source, arm):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", arm == "B")
    monkeypatch.setattr(requests, "post", lambda *a, **k: pytest.fail("network used"))
    replay = phase9.Replay(source, arm, URL)
    with pytest.raises(phase9.OfflineStop):
        review(replay)
    assert [c["provenance"] for c in replay.calls] == ["frozen", "not sent"]


def test_the_opening_uses_one_of_the_review_calls(review):
    _, log = review(Server(_reply(_broken()), _reply("bad")), calls=2)
    server = Server(_reply("bad"))
    result, _ = review(phase9.Replay(phase9.load_source(log.dir), "A", URL, forward=server), calls=2)
    assert result["verdict"] == "INCOMPLETE" and "model-call budget" in result["reason"]
    assert len(server.generations) == 1


@pytest.mark.parametrize("what", ["token count", "generation"])
def test_a_timeout_in_flight_is_recorded_as_a_fault(review, source, what):
    """A failed token count leaves no transcript entry, so only the driver can report it. After a
    failed generation the review can even pass, and it still has a fault."""
    server = Server(_reply(_plan("fixed")))

    def flaky(url, **kwargs):
        late = len(replay.calls) == (1 if what == "token count" else 2)
        if late and url.endswith("/tokenize") == (what == "token count"):
            raise requests.ReadTimeout("late")
        return server(url, **kwargs)

    replay = phase9.Replay(source, "A", URL, forward=flaky)
    result, log = review(replay)
    assert result["verdict"] == ("ERROR" if what == "token count" else "PASS")
    if what == "token count":
        assert len(json.loads((log.dir / "agents/transcript-planner-1.json").read_text())) == 1
    assert replay.report()["faults"] == [{
        "request": what, "after_call": 1 if what == "token count" else 2, "error": "ReadTimeout"}]
    if what == "generation":
        assert replay.report()["live_tokens"] is None   # unknown, not zero


KEY = "secret-key"


@pytest.fixture
def ready(monkeypatch, source, tmp_path):
    """A machine and server that pass the precheck for cell 1. Tests change one thing each."""
    source = replace(source, config={**source.config, "serving_flags": "--port 8000",
                                     "hardware": "gpu", "driver": "1"})
    runs, serving, approved = tmp_path / "runs", tmp_path / "serving", tmp_path / "approved"
    state = SimpleNamespace(
        source=source, live=runs / "phase9-live", serving=serving, count=7, status=200, sent=[],
        model="test", used_ports=[], pong=b"+PONG\r\n", seed=(1,), database=None,
        env={**phase9.phase5_serving(source)}, key=KEY, allocation="7", concurrency="8")
    monkeypatch.setattr(phase9, "RUNS", runs)
    monkeypatch.setattr(phase9, "approved_source", lambda _: source)
    monkeypatch.setattr(phase9, "use_env", lambda env: [
        monkeypatch.setenv(k, v) for k, v in env.items()])

    def server(url, **kwargs):
        assert kwargs["allow_redirects"] is False and kwargs["timeout"] == phase9.CHECK_TIMEOUT
        state.sent.append(url)
        r = Response(status=state.status)
        r._body = {"data": [{"id": state.model}], "count": state.count}
        return r

    class Connection:
        __enter__ = lambda self: self
        __exit__ = lambda *_: None
        close = sendall = lambda *_: None
        recv = lambda *_: state.pong
        execute = lambda *_: SimpleNamespace(fetchone=lambda: state.seed)

    def connect(address, _timeout):
        if address[1] not in [56379, *state.used_ports]:
            raise ConnectionRefusedError
        return Connection()

    def database(*_, **kwargs):
        assert "default_transaction_read_only=on" in kwargs["options"]
        if state.database:
            raise state.database
        return Connection()

    monkeypatch.setattr(requests, "get", server)
    monkeypatch.setattr(requests, "post", server)
    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setattr(psycopg, "connect", database)
    for n in (1, 2):
        report = {"mode": "offline", "ok": True, "arm": phase9.CELLS[n - 1][0],
                  "source_run": source.run,
                  "fingerprint": phase9.Replay(source, "A", URL).fingerprint()}
        (approved / phase9.cell_name(n)).mkdir(parents=True)
        (approved / phase9.cell_name(n) / "replay.json").write_text(json.dumps(report))
    state.approved = approved

    def precheck(n=1):
        serving.mkdir(exist_ok=True)
        (serving / "serving.env").write_text("".join(f"{k}={v}\n" for k, v in state.env.items()))
        (serving / "endpoint.key").write_text(state.key + "\n")
        return phase9.main([
            "live", "--n", str(n), "--endpoint", URL, "--serving-dir", str(serving), "--approved",
            str(approved), "--allocation", state.allocation, "--concurrency", state.concurrency,
            "--check-only"])

    state.precheck = precheck
    return state


def test_check_only_reads_the_server_and_uses_no_cell(ready, capsys):
    assert ready.precheck() == 0
    assert "PRECHECK OK: 01-A-003848" in (out := capsys.readouterr().out) and "CELL USED" not in out
    assert ready.sent == [f"{URL}/models", "http://127.0.0.1:9/tokenize"]
    assert not ready.live.exists()


def _used(ready, n, **launch):
    cell = ready.live / phase9.cell_name(n)
    cell.mkdir(parents=True)
    now = {"protocol_sha256": phase9._sha(phase9.PROTOCOL.read_bytes()), "allocation_id": "7",
           "serving_sha256": phase9._sha(phase9.phase5_serving(ready.source)), "concurrency": 8}
    (cell / "replay.json").write_text(json.dumps({
        "launch": now | launch, "fingerprint": {"code_sha256": phase9.code_sha256()}}))


HOLDER = """import os
import sys
from pathlib import Path
from migproto.core import lock
with lock.execution_lock("test holder"):
    Path(sys.argv[1]).touch()
    sys.stdin.readline()
    os._exit(0)
"""


def _lock_path(n):
    return Path(phase9.cell_env(n, {}, "")["MIGPROTO_LOCK_PATH"])


@contextmanager
def _held(path):
    """Simulate a process exiting without releasing its lock or cleaning up its owner record."""
    marker = path.with_name(path.name + ".ready")
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(marker)], cwd=ROOT,
                              env={**os.environ, "MIGPROTO_LOCK_PATH": str(path)},
                              stdin=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and holder.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.exists() and holder.poll() is None, "the lock holder did not start"
        yield
    finally:
        holder.stdin.close()
        try:
            assert holder.wait(timeout=10) == 0, "the lock holder did not exit cleanly"
        except subprocess.TimeoutExpired:
            holder.kill()
            holder.wait(timeout=5)
            raise
        finally:
            marker.unlink(missing_ok=True)


def test_a_stale_owner_record_does_not_count_as_running(ready):
    ready.concurrency = "1"
    path = _lock_path(5)
    with _held(path):
        assert ready.precheck() == 2
    assert lock.read_owner(path)   # left behind by the abrupt exit
    assert ready.precheck() == 0
    path.write_text(json.dumps({"pid": os.getpid()}))   # its PID now belongs to a live process
    assert ready.precheck() == 0


@pytest.mark.parametrize("case, expected", [
    ("port", "MIGPROTO_SERVING_FLAGS"), ("hardware", "MIGPROTO_SERVING_HARDWARE"),
    ("key", "not a plain token"), ("allocation", "Slurm job ID"), ("approval", "approved offline"),
    ("other cell", "another cell"), ("unauthorized", "HTTP 401"), ("redirect", "HTTP 307"),
    ("model", "does not list"), ("count", "counts 8 opening tokens"), ("app port", "in use"),
    ("cache", "cache did not answer"), ("database", "database is not ready"),
    ("seed", "seed database"), ("lock", "execution is active"), ("busy", "are running"),
    ("probe", "cannot probe"), ("again", "already used"), ("order", "start in order"), ("mixed", "allocation_id")])
def test_precheck_refuses_before_the_cell_is_used(monkeypatch, ready, capsys, case, expected):
    n, holder = 1, nullcontext()
    if case == "port":
        ready.env["MIGPROTO_SERVING_FLAGS"] = f"--port 8001 --api-key {KEY}"
    elif case == "hardware":
        del ready.env["MIGPROTO_SERVING_HARDWARE"]
    elif case == "key":
        ready.key = f"{KEY}\nsecond"
    elif case == "allocation":
        ready.allocation = "unknown"
    elif case in ("approval", "other cell"):
        path = ready.approved / "01-A-003848" / "replay.json"
        change = {"fingerprint": {"code_sha256": "0"}} if case == "approval" else {"arm": "B"}
        path.write_text(json.dumps(json.loads(path.read_text()) | change))
    elif case in ("unauthorized", "redirect"):
        ready.status = {"unauthorized": 401, "redirect": 307}[case]
    elif case == "model":
        ready.model = "other"
    elif case == "count":
        ready.count = 8
    elif case == "app port":
        ready.used_ports = [8012]
    elif case == "cache":
        ready.pong = b"-ERR"
    elif case == "database":
        ready.database = psycopg.OperationalError(f"password {KEY}")
    elif case == "seed":
        ready.seed = None
    elif case in ("lock", "busy"):
        holder = _held(_lock_path(1 if case == "lock" else 5))
        ready.concurrency = "1"
        monkeypatch.setattr(phase9, "check_machine", lambda _: pytest.fail("lock not checked"))
    elif case == "probe":
        def fail(_path):
            raise PermissionError("cannot probe")
        monkeypatch.setattr(lock, "is_locked", fail)
        monkeypatch.setattr(phase9, "check_machine", lambda _: pytest.fail("probe error ignored"))
    elif case == "again":
        _used(ready, 1)
    elif case == "order":
        n = 2
    elif case == "mixed":
        n = 2
        _used(ready, 1, allocation_id="8")
    before = sorted(ready.live.glob("*")) if ready.live.exists() else []
    with holder:
        assert ready.precheck(n) == 2
    err = capsys.readouterr().err
    assert expected in err and "nothing was started" in err and KEY not in err
    assert (sorted(ready.live.glob("*")) if ready.live.exists() else []) == before


def _generation(content, completion, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {
        "content": content if isinstance(content, str) else json.dumps(content)}}],
        "usage": {"prompt_tokens": 3819, "completion_tokens": completion,
                  "total_tokens": 3819 + completion}}


def test_a_pair_runs_through_the_real_driver_into_the_scorer(tmp_path):
    """Record a source, check it offline, run cells 1 and 2 live and score them. Only the services
    are fakes: settings, client, controller, transport and records are the real ones."""
    runs, serving, replies = tmp_path / "runs", tmp_path / "serving", tmp_path / "replies.json"
    approved, key = tmp_path / "approved", "test-key"
    (runs / "arc-batch-20261227-003839").mkdir(parents=True)
    (runs / "arc-batch-20261227-003839" / "source-hashes.json").write_text("{}")
    serving.mkdir()
    (serving / "endpoint.key").write_text(key)
    config = {k: scorer.SETTINGS.get(k) for k in phase9.SERVING} | {"hardware": "gpu", "driver": "1"}
    (serving / "serving.env").write_text("".join(
        f"{k}={v}\n" for k, v in phase9.phase5_serving(SimpleNamespace(config=config)).items()))

    def run(sent, *args):
        replies.write_text(json.dumps(sent))
        done = subprocess.run([sys.executable, str(Path(__file__).with_name("phase9_child.py")),
                               str(runs), str(replies), *args], capture_output=True, text=True)
        assert key not in done.stdout + done.stderr
        return done

    plan = {"plan_id": "p", "stages": [
        {"id": "e", "kind": "sql", "phase": "expand",
         "sql": ["ALTER TABLE account_user ADD COLUMN extra text", FIXED]},
        {"id": "d", "kind": "deploy_new", "migration": "state_only"},
        {"id": "r", "kind": "retire_old"}]}
    broken = json.loads(json.dumps(plan).replace("CREATE TRIGGER", "CREATE TEMP TRIGGER"))
    cut = _generation("{", 5000, "length")
    done = run([_generation(broken, 12_600), cut, cut], "record")
    assert done.returncode == 2, done.stdout + done.stderr   # ERROR: no usable reply, as in Phase 5
    saved, = runs.glob("*-agent-loop-llm")
    source = runs / "20261227-003848-agent-loop-llm"
    shutil.move(saved, source)
    for name in ("events.jsonl", "summary.json"):
        (source / name).write_text((source / name).read_text().replace(saved.name, source.name))

    for n in ("1", "2"):
        done = run([], "offline", "--out", str(approved), "--n", n)
        assert done.returncode == 0, done.stdout + done.stderr
    live = {"A": [_generation('{"', 5000, "length"), _generation(plan, 900), _generation(plan, 800)],
            "B": [_generation({"sql": FIXED}, 100), _generation(plan, 800)]}
    reviews = {}
    for n, arm in enumerate("AB", 1):
        done = run(live[arm], "live", "--n", str(n), "--endpoint", URL, "--serving-dir", str(serving),
                   "--approved", str(approved), "--allocation", "7", "--concurrency", "1")
        assert done.returncode == 0, done.stdout + done.stderr
        assert done.stdout.index("PRECHECK OK") < done.stdout.index("CELL USED")
        cell = runs / "phase9-live" / phase9.cell_name(n)
        reviews[arm] = runs / json.loads((cell / "replay.json").read_text())["run"]
    assert not any(key in f.read_text() for f in runs.rglob("*") if f.is_file())

    def score():
        return scorer.report([(source, reviews["A"], reviews["B"])], {}, runs / "phase9-live")

    result = score()
    pair, = result["pairs"]
    assert pair["A"]["problems"] == pair["B"]["problems"] == []
    # The only thing missing is the other three drafts, so one pair can never advance.
    assert len(result["blockers"]) == 3
    assert all(b.startswith("no pair was given") for b in result["blockers"])
    assert pair["usable"] and result["notes"][0].startswith("launch order unknown")
    assert (pair["A"]["opening"]["tokens"], pair["B"]["opening"]["tokens"]) == (13_538, 3_919)
    assert pair["A"]["review"]["model_calls"] == 4 and pair["B"]["review"]["model_calls"] == 3
    assert pair["B"]["review"]["total_tokens"] == 16_419 + 3_919 + 4_619

    sidecar = runs / "phase9-live" / phase9.cell_name(2) / "replay.json"
    good = sidecar.read_text()
    for change, expected in (({"mode": "offline"}, "not live"), ({"run": reviews["A"].name}, "another run"),
                             ({"calls": json.loads(good)["calls"][:2]}, "do not match")):
        sidecar.write_text(json.dumps(json.loads(good) | change))
        assert expected in " | ".join(score()["blockers"])
    sidecar.write_text(good)
    done = run([], "live", "--n", "2", "--endpoint", URL, "--serving-dir", str(serving), "--approved",
               str(approved), "--allocation", "7", "--concurrency", "1")
    assert done.returncode == 2 and "already used" in done.stderr


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:8000/v1", "http://example.com:8000/v1", "http://127.0.0.1/v1",
    "http://user@127.0.0.1:8000/v1", "http://127.0.0.1:8000/v1?x=1", "http://127.0.0.1:8000"])
def test_unsafe_endpoint_is_refused(url, tmp_path):
    with pytest.raises(phase9.Refused):
        phase9.check_endpoint(url)
    assert phase9.main(["live", "--n", "1", "--endpoint", url, "--serving-dir", str(tmp_path),
                        "--approved", str(tmp_path), "--allocation", "1", "--concurrency", "1"]) == 2


def test_eight_isolated_cells_differ_only_in_the_sql_retry():
    # The order preregistered in research/decisions/phase9-fixed-draft-pairs.md.
    assert phase9.CELLS == [("A", "003848"), ("B", "003848"), ("B", "003854"), ("A", "003854"),
                            ("B", "003851"), ("A", "003851"), ("A", "003900"), ("B", "003900")]
    envs = [phase9.cell_env(n, {}, URL) for n in range(1, 9)]
    varying = {k for k in envs[0] if len({e[k] for e in envs}) > 1}
    isolation = {"MIGPROTO_PORT_OLD", "MIGPROTO_PORT_NEW", "MIGPROTO_LOCK_PATH",
                 "MIGPROTO_CACHE_URL"}
    assert varying == isolation | {"MIGPROTO_SOLO_SQL_RETRY"}
    assert all(len({e[k] for e in envs}) == 8 for k in isolation)


def test_a_cell_cannot_start_twice(source, tmp_path):
    phase9._prepare(1, tmp_path / "live", source)
    with pytest.raises(FileExistsError):
        phase9._prepare(1, tmp_path / "live", source)


@pytest.mark.saleor
@pytest.mark.local_artifacts(*(f"runs/20261227-{s}-agent-loop-llm" for s in phase9.SOURCES))
def test_saved_drafts_reach_their_first_retry_offline(tmp_path):
    """The real prompts and drafts, one process per cell. Needs the local runs and Saleor code."""
    out = tmp_path / "offline"
    done = subprocess.run([sys.executable, str(SCRIPT), "offline", "--out", str(out)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    reports = {p.parent: json.loads(p.read_text()) for p in sorted(out.glob("*/replay.json"))}
    assert len(reports) == 8
    for cell, r in reports.items():
        assert [c["provenance"] for c in r["calls"]] == ["frozen", "not sent"]
        assert r["calls"][1]["schema"] == ("solo_sql_repair" if r["arm"] == "B" else "migration_plan")
        assert str(ROOT) not in json.dumps(r)
        # The scorer accepts the frozen reply and settings, but never counts them as a new arm.
        source = scorer.load_source(ROOT / "runs" / r["source_run"])
        scored = scorer.score_review(cell / r["run"], r["arm"], source, {}, out)
        text = " | ".join(scored["problems"])
        assert "setting " not in text and "frozen reply" not in text
        # The driver's identity, fingerprint, request and event agree with the scorer's own reading.
        assert not any(x in text for x in ("names another", "fingerprint", "another request",
                                           "frozen_opening"))
        assert "'offline', not live" in text
        assert "stopped before" in text and "no final verdict" in text
        assert (scored["opening"]["new_calls"], scored["opening"]["complete"]) == (0, False)
        assert scored["opening"]["valid"] is None and scored["opening"]["tokens"] is None
