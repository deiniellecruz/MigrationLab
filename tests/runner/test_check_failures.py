"""Each data check passes on good data and fails on the damage it exists to catch.

Offline: the runner's own check code and SQL run on an in-memory SQLite copy of the few columns
they read. PostgreSQL behavior itself is covered by the integration tier."""

import sqlite3
from contextlib import nullcontext

import pytest

from migproto.apps.saleor import seed
from migproto.apps.saleor.saleor_app import OpResult
from migproto.core.runlog import RunLog
from migproto.databases.postgresql import db
from migproto.runner import checks

SCHEMA = """
CREATE TABLE account_user (id INTEGER PRIMARY KEY, note TEXT, customer_note TEXT, language_code TEXT);
INSERT INTO account_user VALUES (1, 'call first', 'call first', 'en'), (2, NULL, NULL, 'fr'), (3, '', '', 'de');
CREATE TABLE profile (user_id INTEGER, note TEXT, language_code TEXT);
INSERT INTO profile SELECT id, note, language_code FROM account_user;
"""


class Connection:
    """The parts of a psycopg connection that the checks use."""

    def __init__(self, lite):
        self.lite = lite

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def transaction(self):
        return nullcontext()

    def execute(self, sql, params=None):
        if sql.startswith("SET TRANSACTION"):
            return None
        try:
            return self.lite.execute(sql, params or ())
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise   # a mistake in the test or the check, not a missing table
            raise db.psycopg.errors.UndefinedTable(str(exc)) from exc


class App:
    """One app version reading and writing notes in a shared store."""

    def __init__(self, store, up=True, stale=False):
        self.store, self.up, self.stale = store, up, stale

    def alive(self):
        return self.up

    def write_note(self, pk, value):
        self.store[pk] = value
        return OpResult(True)

    def read_note(self, pk):
        return OpResult(True, "an older value" if self.stale else self.store.get(pk))


@pytest.fixture
def lite(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    monkeypatch.setattr(db, "connect", lambda *a, **k: Connection(conn))
    monkeypatch.setattr(db, "columns", lambda dbname, table: [
        row[1] for row in conn.execute(f"PRAGMA table_info({table})")])
    monkeypatch.setattr(seed, "checksum", lambda *a: "recorded only, never compared")
    yield conn
    conn.close()


@pytest.fixture
def ctx(lite, tmp_path):
    context = checks.Context(RunLog("t", root=tmp_path), "migproto_run_fake", {},
                             expected={1: "call first", 2: None, 3: ""},
                             languages={1: "en", 2: "fr", 3: "de"})
    checks.snapshot_columns(context, ("language_code",))
    return context


CHECKS = {
    "preservation": lambda c: checks.preservation(c, "customer_note", "s"),
    "columns_agree": lambda c: checks.columns_agree(c, "s"),
    "moved": lambda c: checks.moved(c, "s", "profile"),
    "tables_agree": lambda c: checks.tables_agree(c, "s", "profile"),
    "not_null": lambda c: checks.not_null(c, "s", "language_code"),
    "unchanged": lambda c: checks.unchanged(c, "s", "language_code"),
    "columns_after_contract": lambda c: checks.columns_after_contract(
        c, "s", present=("customer_note",), absent=("old_note",)),
}


@pytest.mark.parametrize("name", CHECKS)
def test_a_check_passes_on_good_data(ctx, name):
    assert CHECKS[name](ctx) is True
    assert ctx.log.checks[-1]["outcome"] == "pass"


@pytest.mark.parametrize("name, damage, observed", [
    ("preservation", "UPDATE account_user SET customer_note = 'lost' WHERE id = 1", {"mismatched": 1}),
    ("preservation", "UPDATE account_user SET customer_note = NULL WHERE id = 3", {"mismatched": 1}),
    ("preservation", "DELETE FROM account_user WHERE id = 2", {"missing": 1}),
    ("columns_agree", "UPDATE account_user SET note = 'newer' WHERE id = 1", {"disagreeing_rows": 1}),
    ("columns_agree", "UPDATE account_user SET customer_note = '' WHERE id = 2", {"disagreeing_rows": 1}),
    ("moved", "DELETE FROM profile WHERE user_id = 1", {"missing": 1}),
    ("moved", "UPDATE profile SET language_code = 'en' WHERE user_id = 2", {"mismatched": 1}),
    ("moved", "INSERT INTO profile VALUES (99, 'x', 'en')", {"without_customer": 1}),
    ("moved", "DROP TABLE profile", {"missing": 3}),
    ("tables_agree", "DELETE FROM profile WHERE user_id = 2", {"disagreeing_rows": 1}),
    ("tables_agree", "UPDATE account_user SET note = 'newer' WHERE id = 2", {"disagreeing_rows": 1}),
    ("tables_agree", "DROP TABLE profile", {"disagreeing_rows": None}),
    ("not_null", "UPDATE account_user SET language_code = NULL WHERE id = 1", {"null_rows": 1}),
    ("unchanged", "UPDATE account_user SET language_code = 'xx' WHERE id = 1", {"changed_rows": 1}),
    ("columns_after_contract", "ALTER TABLE account_user ADD COLUMN old_note TEXT",
     {"still_present": ["old_note"], "missing": []}),
    ("columns_after_contract", "ALTER TABLE account_user DROP COLUMN customer_note",
     {"still_present": [], "missing": ["customer_note"]}),
])
def test_a_check_fails_on_damaged_data(ctx, lite, name, damage, observed):
    lite.execute(damage)
    assert CHECKS[name](ctx) is False
    record = ctx.log.checks[-1]
    assert record["outcome"] == "fail"
    assert {key: record["observed"][key] for key in observed} == observed


@pytest.mark.parametrize("new_app, outcome", [
    ({}, "pass"), ({"stale": True}, "fail"), ({"up": False}, "error")])
def test_a_case_needs_the_other_app_to_read_the_value_just_written(ctx, new_app, outcome):
    store = {}
    ctx.servers = {"old": App(store), "new": App(store, **new_app)}
    ctx._free_seed = [1]
    case = "old_write_new_read"
    assert checks.run_case(ctx, case, checks.CATALOGUE[case]) is (outcome == "pass")
    assert ctx.log.checks[-1]["outcome"] == outcome
