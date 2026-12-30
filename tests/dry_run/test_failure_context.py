"""Catalog facts at a dry run's first SQL error. The first test needs no database."""
import json
from types import SimpleNamespace

import pytest

from dry_run_plans import plan

from migproto.databases.postgresql import db
from migproto.dry_run import failure_context, preflight

DUPLICATE = plan(
    "CREATE TABLE zz_ctx (a int, b int, c int REFERENCES account_user (id), "
    "CONSTRAINT zz_ctx_key UNIQUE (b, a))",
    "CREATE INDEX zz_expr ON zz_ctx ((a + b)) WHERE a > 12345",
    "INSERT INTO zz_ctx VALUES (1, 2)",
    "INSERT INTO zz_ctx VALUES (1, 2)",
    "ALTER TABLE zz_ctx RENAME CONSTRAINT zz_ctx_key TO zz_later")


def test_capture_never_raises_and_never_connects_outside_a_run_database(monkeypatch):
    monkeypatch.setattr(db, "connect", lambda *a, **k: pytest.fail("must guard before connecting"))
    exc = Exception("x")
    exc.diag = SimpleNamespace(table_name="account_user", schema_name="public")
    got = failure_context.capture("migproto_seed", {"plan_id": "\ud800"}, "s", exc)
    assert (got["status"], got["reason"]) == ("unavailable", "lookup_failed")
    exc.diag.schema_name = "private"
    got = failure_context.capture("migproto_run_x", {}, "s", exc)
    assert got["reason"] == "no_unambiguous_public_relation"


@pytest.mark.seed
def test_dry_run_captures_keys_before_later_statements_and_leaves_the_report_alone(monkeypatch):
    monkeypatch.setattr(preflight, "ALL_ERRORS", True)   # would rename the constraint
    sink = []
    report = preflight.dry_run("rename-note", DUPLICATE, failure_context_sink=sink)
    assert "zz_ctx_key" in report["first_error"]["error"]
    assert report == preflight.dry_run("rename-note", DUPLICATE)

    got, = sink
    assert got["status"] == "available" and got["stage"] == "expand" and not got["truncated"]
    assert got["relation"] == {"schema": "public", "table": "zz_ctx"}
    constraints = {c.pop("name"): c for c in got["constraints"]}
    assert constraints == {
        "zz_ctx_key": {"kind": "unique", "columns": ["b", "a"], "deferrable": False,
                       "validated": True},
        "zz_ctx_c_fkey": {"kind": "foreign", "columns": ["c"], "deferrable": False,
                          "validated": True, "references": {
                              "schema": "public", "table": "account_user", "columns": ["id"]}}}
    indexes = {i.pop("name"): i for i in got["indexes"]}
    assert indexes["zz_ctx_key"]["key_columns"] == ["b", "a"] and indexes["zz_ctx_key"]["unique"]
    assert indexes["zz_expr"]["key_columns"] == ["<expression>"] and indexes["zz_expr"]["partial"]
    assert "12345" not in json.dumps(got)   # no predicate text
    assert len(json.dumps(got).encode()) <= failure_context.MAX_BYTES


@pytest.mark.seed
def test_unavailable_facts_never_hide_the_sql_error(monkeypatch):
    sink = []
    report = preflight.dry_run("rename-note", plan("SELECT zz_missing()"), failure_context_sink=sink)
    assert "zz_missing" in report["first_error"]["error"]
    assert sink[0]["reason"] == "no_unambiguous_public_relation"

    monkeypatch.setattr(failure_context, "PG_HOST", "db.example.com")
    sink = []
    report = preflight.dry_run("rename-note", DUPLICATE, failure_context_sink=sink)
    assert "zz_ctx_key" in report["first_error"]["error"]
    assert sink[0]["reason"] == "lookup_failed"
