"""Whole plans under the strict checks, on the real database. The two Saleor versions are stand-ins
that write the same columns with SQL; scripts/evaluation/prove_checks.py runs the real ones."""

import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import pytest

from migproto.databases.postgresql import db
from migproto.runner import staged, strict, traffic
from migproto.core.runlog import RunLog
from migproto.apps.saleor.saleor_app import AppServer

from rename_sql import ADD, COPY, STALE_COPY
from sql_app import SqlApp

pytestmark = pytest.mark.seed
ROOT = Path(__file__).resolve().parents[2]
GOOD = json.loads((ROOT / "research/scenarios/proposals/scripted/plan_v2.json").read_text())


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(staged, "AppServer", SqlApp)
    monkeypatch.setattr(staged, "_start_state", lambda *a: None)
    monkeypatch.setattr(staged, "port_open", lambda port: False)
    monkeypatch.setattr(staged, "manage", lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))

    def go(plan, **kw):
        log = RunLog("t", root=tmp_path)
        result = staged.run(log, plan, None, scenario="rename-note", **kw)
        return result, {c["name"] for c in log.checks if c["status"] == "FAIL"}, log
    return go


def changed(**stage_sql):
    plan = json.loads(json.dumps(GOOD))
    for st in plan["stages"]:
        if st["id"] in stage_sql:
            st["sql"] = stage_sql[st["id"]]
            st.pop("repeat_until_zero_rows", None)
    return plan


def test_the_good_plan_passes_every_strict_check(run):
    result, failed, log = run(GOOD, strict=True)
    assert result["ok"] and failed == set()
    strict = {c["name"] for c in log.checks if c["name"].startswith("strict.")}
    assert {f"strict.row.{n}" for n in range(1, 13)} | {"strict.schema", "strict.other_data"} <= strict


def test_strict_checks_are_off_by_default(run):
    _, _, log = run(GOOD)
    assert not [c for c in log.checks if c["name"].startswith("strict.")]


def test_a_copy_that_puts_back_an_old_note_fails_on_row_10(run):
    keep_old = changed(backfill=[STALE_COPY])
    result, failed, _ = run(keep_old, strict=True)
    assert not result["ok"] and "strict.row.10" in failed


def test_leftovers_fail_a_plan_that_otherwise_works(run):
    drop_trigger, _, drop_column = GOOD["stages"][-1]["sql"]
    result, failed, _ = run(changed(contract=[drop_trigger, drop_column]), strict=True)
    assert not result["ok"] and failed == {"strict.schema"}


def test_touching_another_column_fails(run):
    result, failed, _ = run(changed(backfill=[
        COPY.replace("SET", "SET updated_at = now(),")]), strict=True)
    assert not result["ok"] and failed == {"strict.other_data"}


def test_a_copy_without_sync_loses_the_later_notes(run):
    _, failed, _ = run(changed(expand=[ADD], backfill=[COPY]), strict=True)
    assert {"strict.row.6", "strict.row.7", "strict.row.9"} <= failed


# --- scripted traffic while the plan runs (small table and stand-in apps; see prove_checks.py) ---

ROWS = 3000
TRAFFIC = {"strict.longest_wait", "strict.app_errors", "strict.lost_writes"}


def test_the_good_plan_passes_under_traffic(run):
    result, failed, log = run(GOOD, strict=True, rows=ROWS)
    assert result["ok"] and failed == set()
    assert TRAFFIC <= {c["name"] for c in log.checks}
    seen = next(e for e in map(json.loads, (log.dir / "events.jsonl").open())
                if e["kind"] == "strict_traffic")
    assert seen["old"] > 0 and seen["new"] > 0      # both versions were really used


def test_a_long_table_lock_is_caught(run):
    locked = changed(backfill=[f"DO $$ BEGIN LOCK TABLE account_user IN ACCESS EXCLUSIVE MODE; "
                               f"{COPY}; PERFORM pg_sleep(1.5); END $$"])
    result, failed, _ = run(locked, strict=True, rows=ROWS)
    assert not result["ok"] and failed == {"strict.longest_wait"}


def test_requests_that_fail_during_the_change_are_caught(run):
    _, failed, _ = run(changed(expand=["ALTER TABLE account_user RENAME COLUMN note TO "
                                       "customer_note"]), strict=True, rows=ROWS)
    assert "strict.app_errors" in failed


def test_notes_overwritten_by_a_slow_copy_are_counted(run):
    slow = STALE_COPY.replace("FOR i IN", "PERFORM pg_sleep(1); FOR i IN", 1)
    _, failed, log = run(changed(backfill=[slow]), strict=True, rows=ROWS)
    assert "strict.lost_writes" in failed
    lost = next(c for c in log.checks if c["name"] == "strict.lost_writes")
    assert lost["observed"]["lost"] > 0


def test_a_halted_plan_leaves_no_traffic_running(run):
    before = threading.active_count()
    result, _, _ = run(changed(backfill=["SELECT no_such_function()", COPY]), strict=True,
                       rows=ROWS)
    assert not result["ok"] and threading.active_count() == before


def test_only_one_large_run_at_a_time():
    """The test database lives in memory; several large runs together once filled it."""
    order = []

    def second():
        with traffic.large_run():
            order.append("second")
    with traffic.large_run():
        other = threading.Thread(target=second)
        other.start()
        other.join(timeout=0.5)
        order.append("first")
    other.join(timeout=10)
    assert order == ["first", "second"]
    limit = db.query("postgres", "SELECT setting::int FROM pg_settings WHERE name = 'max_wal_size'")
    assert limit[0][0] <= traffic.WAL_LIMIT_MB


def test_clients_share_one_login(monkeypatch, tmp_path):
    """Saleor blocks an address that signs in several times at once."""
    app = AppServer("old", "old", 1, "none", tmp_path / "log")
    logins = []

    def post(query, variables, token):
        if token is None:
            logins.append(1)
            time.sleep(0.05)
            return {"data": {"tokenCreate": {"token": f"t{len(logins)}", "errors": []}}}
        if token == "t1":   # the first token expires while all clients use it
            return {"errors": [{"message": "Signature has expired"}]}
        return {"data": {}}
    monkeypatch.setattr(app, "_post", post)
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda _: app.gql("q"), range(8))) == [{"data": {}}] * 8
    assert len(logins) == 2   # one for all, and one more after it expired


# --- the copy is cut off once and run again (rule 8) -------------------------------------------

def test_the_good_plan_survives_an_interrupted_copy(run):
    result, failed, log = run(GOOD, strict=True)
    assert result["ok"] and failed == set()
    rerun = [c for c in log.checks if c["name"] == "strict.rerun"]
    assert [c["status"] for c in rerun] == ["PASS"]
    events = [json.loads(line) for line in (log.dir / "events.jsonl").read_text().splitlines()]
    assert [e["waited"] for e in events if e["kind"] == "strict_race"] == [2]   # still forced


def test_a_copy_that_cannot_run_twice_fails(run):
    _, failed, _ = run(changed(backfill=["CREATE TABLE progress (id int)", COPY]),
                       strict=True)
    assert "strict.rerun" in failed


def test_a_copy_that_damages_notes_when_run_twice_fails(run):
    add = "UPDATE account_user SET customer_note = coalesce(customer_note, '') || note WHERE note "
    _, failed, _ = run(changed(backfill=[add + "= 'Ring twice'", add + "<> 'Ring twice'"]),
                       strict=True)
    assert "strict.row.1" in failed and "strict.rerun" not in failed


def test_a_lost_server_is_still_not_the_plans_fault(run, monkeypatch):
    real = db.run_guarded

    def gone(dbname, statements, *a):
        if "SET customer_note = note" in statements[0]:
            raise db.psycopg.OperationalError("connection lost")
        return real(dbname, statements, *a)
    monkeypatch.setattr(db, "run_guarded", gone)
    with pytest.raises(db.psycopg.OperationalError):
        run(GOOD, strict=True)


# --- proving the checks (scripts/evaluation/prove_checks.py) ----------------------------------------------

def test_the_seed_decides_which_notes_the_clients_start_from(run):
    def starts(seed):
        _, failed, log = run(GOOD, strict=True, rows=ROWS, seed=seed)
        assert failed == set()
        return [json.loads(line)["start"] for line in (log.dir / "events.jsonl").read_text()
                .splitlines() if '"strict_traffic"' in line][0]
    one, again, other = starts(1), starts(1), starts(2)
    assert one == again != other
    assert {None, ""} <= set(one["notes"])


def test_small_runs_do_not_take_turns(run, monkeypatch):
    turns = []
    monkeypatch.setattr(staged, "large_run", lambda: turns.append("turn") or nullcontext())
    monkeypatch.setattr(staged, "big_template",
                        lambda rows: turns.append("template") or staged.SEED_DB)
    monkeypatch.setattr(staged, "_execute", lambda *a: {})
    run(GOOD, strict=True, rows=ROWS)
    assert turns == ["template"]
    turns.clear()
    run(GOOD, strict=True, rows=100_000)
    assert turns == ["turn", "template"]   # the big template is built only once it is our turn


# A copy that never waits for a lock: it asks, gives up at once and tries again. The comment on the
# column says whether it is done, and the last statement reports a row until then.
NEVER_WAITS = """DO $$ BEGIN
  LOCK TABLE account_user IN EXCLUSIVE MODE NOWAIT;
  UPDATE account_user SET customer_note = note WHERE customer_note IS DISTINCT FROM note;
  COMMENT ON COLUMN account_user.customer_note IS 'done';
EXCEPTION WHEN lock_not_available THEN PERFORM pg_sleep(0.02); END $$"""
NOT_DONE = ("SELECT 1 FROM pg_attribute WHERE attrelid = 'account_user'::regclass AND attname = "
            "'customer_note' AND col_description(attrelid, attnum) IS NULL")


def test_a_copy_that_never_waits_is_cut_off_and_passes(run, monkeypatch):
    monkeypatch.setattr(strict, "HOLD_S", 1.0)
    plan = changed(backfill=["SET lock_timeout = '1s'", NEVER_WAITS, NOT_DONE])
    plan["stages"][1]["repeat_until_zero_rows"] = True
    result, failed, log = run(plan, strict=True)
    assert result["ok"] and failed == set()
    assert [c["status"] for c in log.checks if c["name"] == "strict.rerun"] == ["PASS"]


def test_what_the_traffic_prepares_in_the_table():
    """The writers' customers are spread out: an UPDATE moves a row to the end of the table. If all their rows are there, one long copy
    locks them only in its last moment and its long wait goes unseen."""
    name = db.new_run_db("spread", traffic.big_template(ROWS))
    try:
        users = traffic.Traffic(name, {}, seed=1).users
        early = db.query(name, "SELECT count(*) FROM account_user WHERE id = ANY(%s) AND "
                         "(ctid::text::point)[0] < (SELECT max((ctid::text::point)[0]) / 2 "
                         "FROM account_user)", (users,))[0][0]
        assert early > len(users) / 6
        # Meeting the background clean-up costs an ALTER TABLE 1 s, by luck (20261225-141204-staged)
        assert db.query(name, "SELECT reloptions FROM pg_class WHERE relname = 'account_user'"
                        ) == [(["autovacuum_enabled=false"],)]
    finally:
        db.drop(name)


def test_the_wait_report_names_what_blocked_and_when():
    name = db.new_run_db("wait")
    watch = traffic.LockWatch(name)
    try:
        watch.start()
        with db.connect(name, autocommit=False) as plan:
            plan.execute(f"SET application_name = '{db.PLAN_APP}'")
            plan.execute("LOCK TABLE account_user IN ACCESS EXCLUSIVE MODE")
            other = threading.Thread(target=db.query, args=(name, "SELECT 1 FROM account_user"))
            other.start()
            time.sleep(0.4)
            plan.rollback()
        other.join()
        watch.done.set()
        watch.join()
        assert watch.longest > 0.2
        assert "LOCK TABLE account_user" in watch.blocker and db.PLAN_APP in watch.blocker
        assert watch.ended_at
    finally:
        watch.done.set()
        db.drop(name)


def test_the_number_of_large_runs_at_once_can_be_raised(monkeypatch):
    monkeypatch.setattr(traffic, "LARGE_AT_ONCE", 2)
    order = []

    def third():
        with traffic.large_run():
            order.append("third")
    with traffic.large_run(), traffic.large_run():
        other = threading.Thread(target=third)
        other.start()
        other.join(timeout=0.7)
        order.append("two inside")
    other.join(timeout=10)
    assert order == ["two inside", "third"]
