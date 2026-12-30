"""Optional: the dry run says what the first error depended on (Phase 7 controls)."""
from unittest.mock import patch

import pytest


from migproto.dry_run import dry_diagnose, preflight

FUNC = ("CREATE FUNCTION public.zz_target(old_id bigint) RETURNS bigint LANGUAGE sql STABLE AS "
        "$$ SELECT m.kid FROM public.zz_map m WHERE m.vid = $1 $$")
VIEW = "CREATE MATERIALIZED VIEW public.zz_map AS SELECT id AS vid, id AS kid FROM account_user"
LOWER = "UPDATE account_user SET email = lower(email) WHERE email <> lower(email)"
# Isolates the precondition; renaming duplicates is not a valid merge.
APART = ("UPDATE account_user u SET email = u.id || '-' || u.email WHERE EXISTS (SELECT 1 FROM "
         "account_user k WHERE lower(k.email) = lower(u.email) AND k.id < u.id)")
NOTHING = "DO $$ BEGIN PERFORM 1; END $$"


def plan(*stages):
    return {"plan_id": "p", "stages": [
        *({"id": sid, "kind": "sql", "phase": "backfill", "sql": [sql]} for sid, sql in stages),
        {"id": "deploy", "kind": "deploy_new", "migration": "state_only"},
        {"id": "retire", "kind": "retire_old"}]}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(preflight, "DIAGNOSE", True)


def test_relation_text():
    made = plan(("a", "SELECT 1"), ("b", "DO $$ BEGIN EXECUTE 'CREATE TABLE public.zz_map ()'; END $$"))
    for failed, when in [("a", "listed later"), ("b", "the failed stage"), ("deploy", "listed earlier")]:
        assert f"stage b ({when})" in dry_diagnose.missing_relation(made, failed, "public.zz_map")
    for sql in (
        "SELECT * FROM zz_map", "DROP TABLE zz_map", "CREATE TABLE public.zz_map_old ()",
        "CREATE INDEX zz_map ON account_user (id)", "CREATE TABLE x.zz_map ()",
        'CREATE TABLE public."ZZ_map" ()', "-- CREATE TABLE public.zz_map ()",
        "SELECT 'CREATE TABLE public.zz_map ()'", 'SELECT "CREATE TABLE public.zz_map"',
    ):
        p = plan(("a", "SELECT 1"), ("b", sql))
        assert "No matching CREATE" in dry_diagnose.missing_relation(p, "a", "public.zz_map")
    quoted = plan(("a", "SELECT 1"), ("b", 'CREATE VIEW "Public"."Zz_Map" AS SELECT 1'))
    assert "stage b" in dry_diagnose.missing_relation(quoted, "a", "Public.Zz_Map")


@pytest.mark.seed
def test_missing_relation_names_the_later_stage(on):
    report = preflight.dry_run("merge-duplicates", plan(("function", FUNC), ("relation", VIEW)))
    found, = report["first_error"]["diagnosis"]
    assert "public.zz_map" in found and "stage relation (listed later)" in found


@pytest.mark.seed
def test_duplicate_email_reports_what_each_stage_changed(on):
    report = preflight.dry_run("merge-duplicates", plan(("merge", NOTHING), ("lower", LOWER)))
    found, = report["first_error"]["diagnosis"]
    assert "12 before the first stage, 12 after merge, 12 when lower failed" in found


@pytest.mark.seed
@pytest.mark.saleor
@pytest.mark.parametrize("stages", [
    [("relation", VIEW), ("function", FUNC)], [("apart", APART), ("lower", LOWER)]])
def test_good_controls_get_no_diagnosis(on, stages):
    assert preflight.dry_run("merge-duplicates", plan(*stages))["first_error"] is None


@pytest.mark.seed
@pytest.mark.parametrize("sql", [
    "UPDATE account_user SET nope = 1",                      # another kind of error
    "CREATE TABLE t (a int UNIQUE); INSERT INTO t VALUES (1), (1)"])   # another table's key
def test_other_errors_get_none(on, sql):
    first = preflight.dry_run("merge-duplicates", plan(("s", sql)))["first_error"]
    assert first["stage"] == "s" and "diagnosis" not in first


@pytest.mark.seed
def test_off_by_default_and_changes_nothing_else(monkeypatch):
    bad = plan(("merge", NOTHING), ("lower", LOWER))
    off = preflight.dry_run("merge-duplicates", bad)
    assert "diagnosis" not in off["first_error"]
    monkeypatch.setattr(preflight, "DIAGNOSE", True)
    on = preflight.dry_run("merge-duplicates", bad)
    on["first_error"].pop("diagnosis")
    assert on == off


@pytest.mark.seed
def test_unavailable_count_preserves_original_error(on, monkeypatch):
    monkeypatch.setattr(preflight, "FACTS", False)
    p = plan(("rename", "ALTER TABLE account_user RENAME COLUMN email TO audit_email"),
             ("lower", LOWER))
    report = preflight.dry_run("merge-duplicates", p)
    monkeypatch.setattr(preflight, "DIAGNOSE", False)
    assert report == preflight.dry_run("merge-duplicates", p)
    assert report["first_error"]["stage"] == "lower"


@pytest.mark.seed
def test_account_user_primary_key_has_no_email_diagnosis(on):
    sql = ("UPDATE account_user SET id = (SELECT min(id) FROM account_user) "
           "WHERE id = (SELECT max(id) FROM account_user)")
    report = preflight.dry_run("merge-duplicates", plan(("duplicate_id", sql)))
    assert "userprofile_user_pkey" in report["first_error"]["error"]
    assert "diagnosis" not in report["first_error"]


@pytest.mark.seed
def test_unavailable_counts_are_not_replaced_with_older_values(on, monkeypatch):
    count_original = dry_diagnose.Diagnosis._count
    # Simulate failures as count connections open, leaving preflight's other connections intact.
    def connection(*args, **kwargs):
        raise dry_diagnose.db.psycopg.errors.QueryCanceled()

    def simulate(self):
        if next(status):
            with patch.object(dry_diagnose.db.psycopg, "connect", connection):
                return count_original(self)
        return count_original(self)

    status = iter([True, False, True])
    monkeypatch.setattr(dry_diagnose.Diagnosis, "_count", simulate)
    report = preflight.dry_run("merge-duplicates", plan(("merge", NOTHING), ("lower", LOWER)))
    found, = report["first_error"]["diagnosis"]
    assert "unavailable before the first stage, 12 after merge, unavailable when lower failed" in found
