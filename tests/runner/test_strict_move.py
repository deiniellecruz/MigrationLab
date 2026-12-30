"""The move-columns case: whole plans under its strict checks, on the real database. The two Saleor
versions are stand-ins that write with SQL; scripts/evaluation/prove_checks.py runs the real ones."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from migproto.databases.postgresql import db
from migproto.definitions import scenarios
from migproto.runner import staged, strict, strict_move
from migproto.core.runlog import RunLog
from migproto.apps.saleor.saleor_app import AppServer, OpResult

from move_plan import GOOD, SQL, changed
from sql_app import SqlApp

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "research/scenarios/cases/move-columns.md"
ROWS = 3000
PROFILE = "account_customerprofile"


class MoveApp(SqlApp):
    """The old one knows two columns of account_user, the new one only the new table."""

    def _all(self, *steps):
        """Several statements, all or none. The value is the last one's."""
        try:
            with db.connect(self.db, autocommit=False) as conn:
                row = None
                for sql, params in steps:
                    params = [row[0] if p is Ellipsis else p for p in params]
                    row = conn.execute(sql, params).fetchone()
            return OpResult(row is not None, value=row and row[0])
        except db.psycopg.Error as exc:
            return OpResult(False, error=str(exc))

    def read_profile(self, pk):
        source = (("account_user", "id") if self.role == "old" else (PROFILE, "user_id"))
        res = self._do("SELECT ARRAY[note, language_code] FROM {} WHERE {} = %s".format(*source), pk)
        if res.ok:
            res.value = tuple(res.value)
        elif not res.error and self.role == "new" and self._do(
                "SELECT 1 FROM account_user WHERE id = %s", pk).ok:
            return OpResult(True, value=(None, "en"))   # as the real one: no row, the defaults
        return res

    def read_note(self, pk):
        res = self.read_profile(pk)
        res.value = res.value and res.value[0]
        return res

    def write_profile(self, pk, **values):
        sets = ", ".join(f"{c} = %({c})s" for c in values)
        try:
            with db.connect(self.db, autocommit=False) as conn:
                if not conn.execute("SELECT 1 FROM account_user WHERE id = %s FOR UPDATE",
                                    (pk,)).fetchone():
                    return OpResult(False, error="no such customer")
                args = {"note": None, "language_code": "en", **values, "pk": pk}
                if self.role == "old":
                    conn.execute(f"UPDATE account_user SET {sets}, updated_at = now() "
                                 "WHERE id = %(pk)s", args)
                elif not conn.execute(f"UPDATE {PROFILE} SET {sets} WHERE user_id = %(pk)s", args
                                      ).rowcount:
                    conn.execute(f"INSERT INTO {PROFILE} (user_id, note, language_code) VALUES "
                                 "(%(pk)s, %(note)s, %(language_code)s)", args)
            return OpResult(True)
        except db.psycopg.Error as exc:
            return OpResult(False, error=str(exc))

    def write_note(self, pk, note):
        return self.write_profile(pk, note=note)

    def create_customer(self, email, note, include_note=True, language=None):
        cols = ", ".join(r[0] for r in db.query(
            self.db, "SELECT column_name FROM information_schema.columns WHERE table_name = "
            "'account_user' AND column_name NOT IN ('id', 'email', 'uuid', 'note', "
            "'language_code', 'external_reference')"))
        language = language or "en"
        if self.role == "old":
            return self._do(f"INSERT INTO account_user (email, uuid, note, language_code, {cols}) "
                            f"SELECT %s, gen_random_uuid(), %s, %s, {cols} FROM account_user "
                            "ORDER BY id LIMIT 1 RETURNING id", email, note, language)
        return self._all(
            (f"INSERT INTO account_user (email, uuid, {cols}) SELECT %s, gen_random_uuid(), {cols} "
             "FROM account_user ORDER BY id LIMIT 1 RETURNING id", [email]),
            (f"INSERT INTO {PROFILE} (user_id, note, language_code) VALUES (%s, %s, %s) "
             "ON CONFLICT (user_id) DO UPDATE SET note = EXCLUDED.note, "
             "language_code = EXCLUDED.language_code RETURNING user_id", [..., note, language]))

    def delete_customer(self, pk):
        if self.role == "new":
            self._do(f"DELETE FROM {PROFILE} WHERE user_id = %s", pk)
        return self._do("DELETE FROM account_user WHERE id = %s RETURNING id", pk)


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(staged, "AppServer", MoveApp)
    monkeypatch.setattr(staged, "_start_state", lambda *a: None)
    monkeypatch.setattr(staged, "port_open", lambda port: False)
    monkeypatch.setattr(staged, "manage", lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))

    def go(plan, **kw):
        log = RunLog("t", root=tmp_path)
        result = staged.run(log, plan, None, scenario="move-columns", **{"strict": True, **kw})
        return result, {c["name"] for c in log.checks if c["status"] == "FAIL"}, log
    return go


# --- the approved page -------------------------------------------------------------------------

def _value(text):
    text = text.strip()
    if text in ("no row", "(no customer yet)"):
        return strict.GONE
    note, language = (re.fullmatch(r"`(.*)`", part.strip())[1] for part in text.split(","))
    return {"NULL": None, '""': ""}.get(note, note), language


def test_the_rows_are_the_ones_the_owner_approved():
    page = [line.split("|")[1:-1] for line in PAGE.read_text().splitlines()
            if re.match(r"\| \d+ ", line)]
    assert len(page) == 12
    assert [(r.number, r.start, r.end) for r in strict_move.ROWS] == [
        (int(n), _value(start), _value(end)) for n, start, _, end in page]


# --- whole plans -------------------------------------------------------------------------------

@pytest.mark.seed
def test_the_good_plan_passes_every_check(run):
    result, failed, log = run(GOOD, rows=ROWS)
    assert failed == set() and result["ok"]
    names = {c["name"] for c in log.checks if c["status"] == "PASS"}
    assert {f"strict.row.{n}" for n in range(1, 13)} | {
        "strict.schema", "strict.other_data", "strict.longest_wait", "strict.app_errors",
        "strict.lost_writes", "strict.rerun"} <= names
    assert {"case.old_language_new_read", "case.new_language_old_read", "case.old_delete_new_gone",
            "case.new_delete_old_gone", "case.old_create_language_new_read",
            "case.new_create_language_old_read"} <= names
    seen = next(e for e in map(json.loads, (log.dir / "events.jsonl").open())
                if e["kind"] == "strict_traffic")
    assert seen["created"] > 0 and seen["deleted"] > 0


def test_the_other_checks_also_run_without_strict():
    sc = scenarios.get("move-columns")
    assert sc.moved_to == PROFILE and sc.absent_after_contract == ("note", "language_code")


@pytest.mark.seed
def test_a_one_time_copy_misses_later_changes(run):
    _, failed, _ = run(changed(expand=SQL["expand"][:2]))
    assert {"strict.row.4", "strict.row.8", "case.old_write_new_read"} <= failed


@pytest.mark.seed
def test_one_way_sync_is_caught(run):
    _, failed, _ = run(changed(expand=[s for s in SQL["expand"] if "user_from_profile" not in s]))
    assert {"case.new_write_old_read", "case.new_language_old_read"} <= failed
    assert "case.old_write_new_read" not in failed


@pytest.mark.seed
def test_a_required_old_column_stops_the_new_app_from_creating_customers(run):
    _, failed, _ = run(changed(expand=[s for s in SQL["expand"] if "SET DEFAULT" not in s]))
    assert {"case.new_create_old_read", "strict.row.9"} <= failed


@pytest.mark.seed
@pytest.mark.parametrize("link", [" REFERENCES account_user (id) DEFERRABLE INITIALLY DEFERRED", ""])
def test_forgotten_deletions_are_caught(run, link):
    """With a plain link the old app cannot delete; without one the row stays behind."""
    first = SQL["expand"][0].replace(" REFERENCES account_user (id) ON DELETE CASCADE", link)
    _, failed, _ = run(changed(expand=[first, *SQL["expand"][1:]]))
    assert "strict.row.12" in failed
    assert "case.old_delete_new_gone" in failed if link else "deploy_new.moved" in failed


@pytest.mark.seed
def test_copying_only_customers_with_a_note_is_caught(run):
    some = SQL["backfill"][0].replace("WHERE NOT", "WHERE u.note IS NOT NULL AND NOT")
    _, failed, _ = run(changed(repeat=True, backfill=[some]))
    assert {"strict.row.2", "backfill.moved"} <= failed


@pytest.mark.seed
def test_a_copy_that_overwrites_a_newer_value_is_caught(run):
    stale = ("INSERT INTO account_customerprofile (user_id, note, language_code) "
             "SELECT id, note, language_code FROM account_user ORDER BY id FOR KEY SHARE "
             "ON CONFLICT (user_id) DO UPDATE SET note = EXCLUDED.note, "
             "language_code = EXCLUDED.language_code")
    _, failed, _ = run(changed(backfill=[stale]))
    assert "strict.row.10" in failed


@pytest.mark.seed
def test_a_copy_that_revives_a_deleted_customer_is_caught(run):
    """Read first, written later, into a table without a link to the customers."""
    first = SQL["expand"][0].replace(" REFERENCES account_user (id) ON DELETE CASCADE", "")
    gone = ("CREATE FUNCTION gone() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN DELETE FROM "
            "account_customerprofile WHERE user_id = OLD.id; RETURN NULL; END; $$",
            "CREATE TRIGGER gone AFTER DELETE ON account_user FOR EACH ROW EXECUTE FUNCTION gone()")
    blind = SQL["backfill"][0].replace("FOR NO KEY UPDATE OF u ", "")
    _, failed, _ = run(changed(repeat=True, expand=[first, *SQL["expand"][1:], *gone],
                               backfill=[blind]))
    assert "strict.row.11" in failed


@pytest.mark.seed
@pytest.mark.parametrize("extra, word", [
    ("CREATE INDEX leftover ON account_customerprofile (note)", "leftover"),
    ("ALTER TABLE account_customerprofile ADD COLUMN extra int", "extra"),
    ("ALTER TABLE account_customerprofile ALTER COLUMN language_code DROP NOT NULL", "language_code"),
    ("ALTER TABLE account_customerprofile ALTER COLUMN note TYPE varchar(5000)", "note"),
    ("ALTER TABLE account_customerprofile DROP CONSTRAINT account_customerprofile_pkey", "one row"),
    ("ALTER TABLE account_user ALTER COLUMN last_name TYPE text", "last_name"),
])
def test_only_the_move_may_be_left_behind(run, extra, word):
    _, failed, log = run(changed(contract=[*SQL["contract"], extra]))
    assert failed == {"strict.schema"}
    found = next(c for c in log.checks if c["name"] == "strict.schema")["observed"]["differences"]
    assert any(word in f for f in found), found


@pytest.mark.seed
def test_the_names_of_the_key_and_the_link_are_free_and_the_link_is_optional():
    before_db = db.new_run_db("move")
    try:
        before = strict.catalog(before_db)
        db.run_guarded(before_db, [
            "CREATE TABLE account_customerprofile (user_id integer CONSTRAINT my_key PRIMARY KEY, "
            "note text, language_code varchar(35) NOT NULL)",
            "ALTER TABLE account_user DROP COLUMN note, DROP COLUMN language_code"])
        assert strict_move.schema_differences(before, strict.catalog(before_db)) == []
        db.run_guarded(before_db, ["ALTER TABLE account_customerprofile ADD CONSTRAINT my_link "
                                   "FOREIGN KEY (user_id) REFERENCES account_user (id)"])
        assert strict_move.schema_differences(before, strict.catalog(before_db)) == []
        nothing = strict_move.schema_differences(before, before)
        assert any(PROFILE in f for f in nothing) and any("language_code" in f for f in nothing)
    finally:
        db.drop(before_db)


# --- what agents may see, and the app client ----------------------------------------------------

def test_the_rules_hold_none_of_the_answers():
    text = strict_move.rules(100_000)
    assert "100,000" in text and "Ring twice" not in text
    assert "ON CONFLICT" not in text and "CASCADE" not in text


def test_every_check_has_feedback_without_the_answer():
    for name in ["strict.row.1", "strict.schema", "strict.other_data", "strict.longest_wait",
                 "strict.app_errors", "strict.lost_writes", "strict.rerun"]:
        shown = strict_move.feedback({"name": name, "expected": {"x": "ANSWER"},
                                      "observed": {"y": 1}})
        assert shown["rule"] and "ANSWER" not in json.dumps(shown)


def test_each_case_finds_its_own_strict_checks():
    def of(name):
        return strict.for_scenario(scenarios.get(name))
    assert of("rename-note") is strict and of("move-columns") is strict_move
    assert of("drop-column") is None


def test_the_client_sends_and_reads_languages(monkeypatch, tmp_path):
    app, sent = AppServer("new", "old", 1, "none", tmp_path / "log"), []

    def gql(query, variables=None):
        sent.append((query, variables))
        user = {"id": "VXNlcjo3", "note": "n", "languageCode": "EN_GB"}
        return {"data": {"user": user, **{m: {"user": user, "errors": []} for m in
                         ("customerUpdate", "customerCreate", "customerDelete")}}}
    monkeypatch.setattr(app, "gql", gql)
    assert app.read_profile(7).value == ("n", "en-gb")
    assert app.write_profile(7, language_code="fr").ok
    assert sent[-1][1]["input"] == {"languageCode": "FR"}
    assert app.write_profile(7, note=None).ok and sent[-1][1]["input"] == {"note": None}
    assert app.create_customer("a@b.c", "n", language="de").value == 7
    assert "DE" in json.dumps(sent[-1][1])
    assert app.delete_customer(7).ok and "customerDelete" in sent[-1][0]
