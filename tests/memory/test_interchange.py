"""Replay documents round-trip through the existing adapter, store and UI, or are refused."""

import copy
import hashlib
import json
import shutil
import threading
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

from migproto.memory import adapter, interchange, query, store
from migproto.memory.interchange import InterchangeError
from migproto.ui import server

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
V1_RUN = FIXTURES / "v1-synthetic-staged"        # synthetic, v1 checks
LOOP_RUN = FIXTURES / "synthetic-review"    # synthetic, v0 checks, two attempts, v1 claim
EXAMPLES = sorted(p.parent for p in (ROOT / "examples").glob("*/events.jsonl"))
RID = "20260102-030405-staged"


def tiny() -> dict:
    """The smallest useful v1 run: one pass, one refusal, one claim about the refusal."""
    scope = {"contract_version": adapter.V1, "run_id": RID, "attempt_id": f"{RID}/a1"}
    check = {"kind": "check", "provenance": "manual", **scope, "executed_by": "runner"}
    return {
        "schema_version": interchange.VERSION, "run_id": RID, "recorded_run_id": RID,
        "summary": {"command": "staged", "verdict": "FAIL", "run_id": RID, "plan_id": "p1",
                    "checks_total": 2, "checks_failed": ["gate"],
                    "outcome_counts": {f"{RID}/a1": {"pass": 1, "refused": 1, "error": 0}}},
        "manifest": None,
        "events": [
            {"t": 0.1, **check, "name": "case.read", "status": "PASS", "outcome": "pass",
             "observation_id": f"{RID}/a1/case.read#0", "app_version": "old",
             "steps": [{"app": "old", "op": "read", "user": "A", "ok": True, "value": "é\u2028x",
                        "error": None}]},
            {"t": 0.2, **check, "name": "gate", "status": "FAIL", "outcome": "refused",
             "observation_id": f"{RID}/a1/gate#1"},
            {"t": 0.3, "kind": "agent_claim", "provenance": "agent:m", **scope, "role": "tester",
             "claim_id": f"{RID}/a1/tester-report/0", "claim_kind": "diagnosis",
             "text": "The gate refused.", "evidence": [f"{RID}/a1/gate#1"]},
            {"t": 0.4, "kind": "summary", "provenance": "runner", **scope, "verdict": "FAIL"},
        ],
        "plans": {"plan-p1.json": {"plan_id": "p1", "stages": [{"id": "s", "kind": "sql"}]}},
        "sql": {"plan-p1.sql": "SELECT 1;\n"},
        "agents": {"trace": {"session_id": RID, "url": "https://trace.example/1"},
                   "model_calls": [{"role": "tester", "seconds": 1.5,
                                    "usage": {"total_tokens": 7}, "error": None}]},
    }


def digest(directory: Path) -> dict:
    return {str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*")) if p.is_file()}


@pytest.fixture
def examples_unreserved(tmp_path, monkeypatch):
    monkeypatch.setattr(interchange, "EXAMPLES", tmp_path / "no-committed-examples")


def test_tiny_document_is_valid_and_text_round_trips():
    assert interchange.loads(interchange.dumps(tiny())) == tiny()


@pytest.mark.parametrize("run_dir", [V1_RUN, LOOP_RUN, *EXAMPLES], ids=lambda p: p.name)
def test_recorded_runs_load_the_same_after_a_round_trip(run_dir, tmp_path, examples_unreserved):
    before = digest(run_dir)
    doc = interchange.loads(interchange.dumps(interchange.export_run(run_dir)))
    copied = adapter.load(interchange.write_run(doc, tmp_path))
    original = adapter.load(run_dir)
    for record in (copied, original):
        del record["path"], record["source_kind"]
    assert copied == original        # unknown (None) scope included
    assert digest(run_dir) == before


def test_import_reaches_the_existing_store_and_ui(tmp_path):
    conn = store.connect(":memory:")
    for doc in (interchange.export_run(LOOP_RUN), tiny()):
        interchange.ingest_document(conn, doc, tmp_path)
    httpd = server.LocalHTTPServer(("127.0.0.1", 0), server.make_handler(
        conn, threading.Lock(), runs_root=tmp_path))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def get(path):
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}{path}") as r:
            return json.loads(r.read())

    try:
        assert {r["run_id"] for r in get("/api/runs")["runs"]} == {LOOP_RUN.name, RID}
        run = get(f"/api/run?id={LOOP_RUN.name}")
        assert run["source_kind"] == "fixture"     # agent retrieval skips fixtures
        first, second = run["attempts"]
        assert [f["check_name"] for f in query.query_observations(
            conn, attempt_id=first["attempt_id"], status="FAIL")] == ["retirement_gate"]
        assert (first["checks_failed"], second["checks_failed"]) == (1, 0)
        claim = next(c for c in first["claims"] if c["structured"])
        assert claim["provenance"] == "agent:nemotron-3.5-lightning"
        assert sorted(e["resolved"] for e in claim["evidence"]) == [0, 1]   # both kept
        gate = get("/api/observation?id=" + quote(f"{RID}/a1/gate#1", safe=""))
        assert (gate["outcome"], gate["executed_by"], gate["app_scope"]) == ("refused", "runner", None)
        assert get(f"/api/run?id={RID}")["results"]["total_tokens"] == 7
    finally:
        httpd.shutdown()


def event(i, **changes):
    return lambda d: d["events"][i].update(changes)


def drop(i, key):
    return lambda d: d["events"][i].pop(key)


def put(section, **changes):
    return lambda d: d[section].update(changes)


def top(**changes):
    return lambda d: d.update(changes)


BAD = {
    # shape and types
    "other version": (top(schema_version="migproto.replay/v2"), "schema_version"),
    "extra top-level key": (top(note="x"), "unknown key"),
    "missing section": (lambda d: d.pop("events"), "missing 'events'"),
    "no events": (top(events=[]), "too few items"),
    "status type": (event(0, status=True), "expected one of"),
    "unknown outcome": (event(0, outcome="maybe"), "expected one of"),
    "unknown record version": (event(0, contract_version="migproto.contracts/v9"), "one of"),
    "step type": (event(0, steps=[{"ok": "yes"}]), r"steps\[0\]\.ok"),
    "missing provenance": (drop(0, "provenance"), "missing 'provenance'"),
    "boolean count": (put("summary", checks_total=True), "checks_total"),
    "token type": (put("agents", model_calls=[{"usage": {"total_tokens": "7"}}]), "total_tokens"),
    "trace link": (put("agents", trace={"url": "javascript:alert(1)"}), "not allowed here"),
    "transcript": (put("agents", **{"transcript-planner-1": []}), "not allowed here"),
    "infinite number": (event(0, t=float("inf")), "finite"),
    "huge integer": (event(0, extra=2**70), "out of range"),
    "broken unicode": (event(0, extra="\ud800"), "Unicode"),
    "not JSON": (event(0, extra={1, 2}), "not a JSON value"),
    # identity and attempts
    "another recorded run": (top(recorded_run_id="other"), "recorded_run_id"),
    "event of another run": (event(1, run_id="other"), "records name runs"),
    "attempt of another run": (event(3, attempt_id="other/a1"), "belongs to another run"),
    "trace of another run": (put("agents", trace={"session_id": "other"}), "another run"),
    "reserved seq": (event(0, seq=9), "reserved"),
    "attempt never started": (event(1, attempt_id=f"{RID}/a2", observation_id=f"{RID}/a2/gate#1"),
                              "never started"),
    "summary attempt": (put("summary", attempts=[{"attempt": 2}]), "never started"),
    "plan mismatch": (event(0, plan_id="p2"), "not the plan"),
    "plan file mismatch": (put("plans", **{"plan-p2.json": {"plan_id": "p1", "stages": []}}),
                           "another plan"),
    # runner observations
    "agent executed a check": (event(0, executed_by="agent:m"), "executed_by"),
    "unscoped v1 check": (drop(0, "observation_id"), "missing 'observation_id'"),
    "wrong observation id": (event(0, observation_id=f"{RID}/a1/case.read#7"), "observation_id"),
    "reordered events": (lambda d: d["events"].reverse(), "observation_id"),
    "outcome contradicts status": (event(1, status="PASS"), "contradicts"),
    "v1 fields without version": (drop(0, "contract_version"), "no v1 contract_version"),
    # claims
    "claim by the runner": (event(2, provenance="runner"), "not a runner result"),
    "claim with a result": (event(2, outcome="pass"), "not a runner result"),
    "foreign evidence": (event(2, evidence=["other/a1/gate#1"]), "belongs to another run"),
    "repeated claim": (lambda d: d["events"].append(copy.deepcopy(d["events"][2])), "twice"),
    # summary
    "check count": (put("summary", checks_total=3), "counts 3 checks"),
    "hidden failure": (put("summary", checks_failed=[]), "checks_failed"),
    "outcome counts": (put("summary", outcome_counts={"pass": 2}), "outcome_counts"),
    "verdicts differ": (event(3, verdict="PASS"), "different verdicts"),
    "manifest differs": (top(manifest={"verdict": "PASS"}), "disagree on verdict"),
}


@pytest.mark.parametrize("change,message", BAD.values(), ids=BAD.keys())
def test_bad_documents_are_refused_before_writing(change, message, tmp_path):
    doc = tiny()
    change(doc)
    with pytest.raises(InterchangeError, match=message):
        interchange.write_run(doc, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_pass_cannot_hide_a_failure_in_the_final_attempt():
    doc = tiny()
    doc["summary"]["verdict"] = doc["events"][3]["verdict"] = "PASS"
    with pytest.raises(InterchangeError, match="final attempt"):
        interchange.validate(doc)


@pytest.mark.parametrize("name", ["../x", "..", "a/b", "/tmp/x", ".hidden", "a\\b", "a\n", "a\0", ""])
def test_names_cannot_leave_the_run_directory(name, tmp_path):
    changes = [top(run_id=name), put("agents", **{name: {}}), put("sql", **{f"{name}.sql": ""}),
               put("plans", **{f"plan-{name}.json": {"plan_id": name, "stages": []}})]
    for change in changes:
        doc = tiny()
        change(doc)
        with pytest.raises(InterchangeError, match="not allowed here"):
            interchange.write_run(doc, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("text", [
    "", "{", "[]", "null", b"\xff", '{"a": 1, "a": 2}', '{"a": NaN}', '{"a": 1e999}',
    "[" * 100_000, "[" * 200 + "]" * 200])
def test_unreadable_text_is_refused(text):
    with pytest.raises(InterchangeError):
        interchange.loads(text)


def test_size_limit(monkeypatch):
    text = interchange.dumps(tiny())
    monkeypatch.setattr(interchange, "MAX_BYTES", 100)
    with pytest.raises(InterchangeError, match="larger than"):
        interchange.loads(text)


def test_existing_runs_are_never_replaced_or_mixed(tmp_path):
    target = interchange.write_run(tiny(), tmp_path / "a")
    before = digest(target)
    with pytest.raises(InterchangeError, match="already exists"):
        interchange.write_run(tiny(), tmp_path / "a")
    assert digest(target) == before

    conn = store.connect(":memory:")
    interchange.ingest_document(conn, tiny(), tmp_path / "b")
    renamed = {**tiny(), "run_id": "renamed-copy"}     # same recorded observation IDs
    for doc in (tiny(), renamed):
        with pytest.raises(InterchangeError, match="store already has"):
            interchange.ingest_document(conn, doc, tmp_path / "c")
    assert not (tmp_path / "c").exists()
    assert conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1


def test_committed_examples_are_protected(tmp_path):
    with pytest.raises(InterchangeError, match="refusing to write"):
        interchange.write_run(tiny(), ROOT)
    assert not (ROOT / "examples" / RID).exists()
    with pytest.raises(InterchangeError, match="committed example"):
        interchange.write_run({**tiny(), "run_id": EXAMPLES[0].name}, tmp_path)


def test_text_the_adapter_would_change_is_refused(tmp_path):
    doc = tiny()
    doc["sql"]["plan-p1.sql"] = "SELECT 1;\r\n"
    with pytest.raises(InterchangeError, match="round trip"):
        interchange.write_run(doc, tmp_path)
    assert list((tmp_path / "examples").iterdir()) == []


def test_export_leaves_out_transcripts_and_refuses_unfinished_runs(tmp_path):
    run = tmp_path / LOOP_RUN.name
    shutil.copytree(LOOP_RUN, run)
    (run / "agents" / "transcript-planner-1.json").write_text('[{"prompt": "secret"}]')
    doc = interchange.export_run(run)
    assert doc == interchange.export_run(LOOP_RUN) and "secret" not in interchange.dumps(doc)
    (run / "summary.json").unlink()
    with pytest.raises(InterchangeError, match="not finished"):
        interchange.export_run(run)
