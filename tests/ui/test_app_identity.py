"""The recorded application in replay: shown as recorded, unknown when absent, never pooled.

Synthetic run folders only.
"""

import json
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from migproto.memory import adapter, query, store
from migproto.ui import server

APP_JS = Path(server.__file__).parent / "static" / "app.js"
TICKETS = "20261227-100001-staged"
SALEOR = "20261227-100002-staged"
OLD = "20261227-100003-staged"


def write_run(root, run_id, *, event_app=None, summary_app=None, scenario="rename-note",
              verdict="PASS", **summary):
    path = root / run_id
    path.mkdir(parents=True)
    event = {"kind": "scenario", "scenario": scenario, "title": "a title"}
    if event_app is not None:
        event["app_id"] = event_app
    check = {"kind": "check", "name": "case.old_create_new_read", "status": "FAIL"}
    (path / "events.jsonl").write_text(json.dumps(event) + "\n" + json.dumps(check) + "\n")
    body = {"run_id": run_id, "command": "staged", "verdict": verdict, "scenario": scenario,
            **summary}
    if summary_app is not None:
        body["app_id"] = summary_app
    (path / "summary.json").write_text(json.dumps(body))
    return path


@pytest.fixture
def root(tmp_path):
    write_run(tmp_path, TICKETS, event_app="tickets", summary_app="tickets",
              scenario="tickets-rename-memo")
    write_run(tmp_path, SALEOR, event_app="saleor")   # Saleor summaries carry no app_id
    write_run(tmp_path, OLD)
    return tmp_path


@pytest.fixture
def conn(root):
    conn = store.connect(":memory:")
    store.ingest_all(conn, sources=(root,))
    return conn


@pytest.mark.parametrize("event_app, summary_app, expected", [
    ("tickets", "tickets", "tickets"), ("saleor", None, "saleor"), (None, "tickets", "tickets"),
    (None, None, None), ("saleor", "tickets", None), (7, None, None)])
def test_only_the_recorded_application_counts(tmp_path, event_app, summary_app, expected):
    # The scenario name alone says "tickets"; that must not fill in a missing app_id.
    path = write_run(tmp_path, "run", event_app=event_app, summary_app=summary_app,
                     scenario="tickets-rename-memo")
    assert adapter.load(path)["meta"]["app_id"] == expected


def test_run_detail_and_library_agree(conn):
    expected = {TICKETS: "tickets", SALEOR: "saleor", OLD: None}
    assert {r["run_id"]: r["app_id"] for r in query.list_runs(conn)} == expected
    assert {run: query.run_detail(conn, run)["meta"]["app_id"] for run in expected} == expected


def test_a_run_stored_before_the_field_existed_still_shows_it(conn):
    conn.execute("UPDATE runs SET meta_json = json_remove(meta_json, '$.app_id')")
    assert query.run_detail(conn, TICKETS)["meta"]["app_id"] == "tickets"
    assert query.run_detail(conn, SALEOR)["meta"]["app_id"] == "saleor"
    assert query.run_detail(conn, OLD)["meta"]["app_id"] is None
    assert {r["run_id"]: r["app_id"] for r in query.list_runs(conn)}[TICKETS] == "tickets"


def test_ticket_failures_are_not_described_with_saleor_words(conn):
    def title(run):
        return query.run_detail(conn, run)["attempts"][0]["failures"][0]["title"]
    assert title(TICKETS) == "A ticket created by the old app did not work in the new app"
    assert title(OLD) == "A customer created by the old app did not work in the new app"


def test_api_shows_the_application(root, conn):
    httpd = server.LocalHTTPServer(("127.0.0.1", 0), server.make_handler(
        conn, threading.Lock(), runs_root=root))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def get(path):
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}{path}") as r:
            return json.loads(r.read())
    try:
        assert get(f"/api/run?id={TICKETS}")["meta"]["app_id"] == "tickets"
        assert get(f"/api/run?id={OLD}")["meta"]["app_id"] is None
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_live_review_refuses_the_tickets_scenario():
    from migproto.agents.prompts import request
    with pytest.raises(ValueError, match="tickets-rename-memo"):
        request.load_review_request(None, "llm", "solo", "tickets-rename-memo")


def test_the_page_escapes_the_application_and_claims_no_second_judge():
    source = APP_JS.read_text(encoding="utf-8")
    assert "if (runs.some(isOtherApp))" in source   # another application is never compared
    if not (node := shutil.which("node")):
        return   # the assertions below need a JavaScript engine; the ones above always run
    helpers = "\n".join(re.search(pattern, source, re.S | re.M).group() for pattern in (
        r"^const esc = .*?\]\)\);$", r"^const unknown = .*?;$", r"^const val = .*?;$",
        r"^const APP_NAMES = .*?^}$"))
    cases = [{"app_id": "tickets", "verdict": "PASS"}, {"app_id": "tickets", "verdict": "FAIL"},
             {"app_id": "saleor", "verdict": "PASS"}, {"verdict": "PASS"},
             {"app_id": "<img src=x>", "verdict": "FAIL"}]
    script = (f"{helpers}\nconsole.log(JSON.stringify({json.dumps(cases)}.map((meta) => "
              "appBadges({meta}))))")
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    passed, failed, saleor, old, hostile = out
    assert "application: Tickets" in passed and "Runner PASS, no second judge" in passed
    assert "PASS" not in failed and "no second judge" in failed
    assert "application: Saleor" in saleor and "judge" not in saleor
    assert "unknown" in old and "Saleor" not in old and "judge" not in old
    assert "<img" not in hostile and "&lt;img" in hostile
