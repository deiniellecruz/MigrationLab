"""Strict checks: the owner's answers, forced races during the copy, and what is left behind."""

import re
from pathlib import Path

import pytest

from migproto.databases.postgresql import db
from migproto.runner import strict

from rename_sql import ADD, COPY, STALE_COPY

PAGE = Path(__file__).resolve().parents[2] / "research" / "scenarios" / "cases" / "rename-note.md"

SYNC = ("CREATE FUNCTION s() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF NEW.note IS DISTINCT FROM OLD.note THEN NEW.customer_note := NEW.note; END IF; "
        "RETURN NEW; END; $$",
        "CREATE TRIGGER s BEFORE UPDATE ON account_user FOR EACH ROW EXECUTE FUNCTION s()")


def _page_value(text):
    text = text.strip()
    if text == "no customer" or text.startswith("(no customer"):
        return strict.GONE
    if text.startswith("2,000 times"):
        return "x" * 2000
    text = re.fullmatch(r"`(.*)`", text)[1]
    return {"NULL": None, '""': ""}.get(text, text)


def test_the_rows_are_the_ones_the_owner_approved():
    page = [[c for c in line.split("|")[1:-1]] for line in PAGE.read_text().splitlines()
            if re.match(r"\| \d+ ", line)]
    assert [(r.number, r.start, r.end) for r in strict.ROWS] == [
        (int(n), _page_value(start), _page_value(end)) for n, start, _, end in page]


@pytest.fixture
def run_db():
    name = db.new_run_db("strict")
    yield name
    db.drop(name)


def _race(run_db, *copy):
    db.run_guarded(run_db, [ADD, *SYNC])
    ids = [r[0] for r in db.query(run_db, "SELECT id FROM account_user ORDER BY id DESC LIMIT 2")]
    db.run_guarded(run_db, [f"UPDATE account_user SET note = 'A' WHERE id IN ({ids[0]}, {ids[1]})",
                            f"UPDATE account_user SET customer_note = NULL "
                            f"WHERE id IN ({ids[0]}, {ids[1]})"])
    with strict.edits_during(run_db, [
            ("UPDATE account_user SET note = 'G' WHERE id = %s", ids[0]),
            ("DELETE FROM account_user WHERE id = %s", ids[1])]) as race:
        db.run_guarded(run_db, list(copy))
    rows = dict(db.query(run_db, "SELECT id, customer_note FROM account_user WHERE id = ANY(%s)",
                         (ids,)))
    return race.waited, rows.get(ids[0]), ids[1] in rows


@pytest.mark.seed
def test_an_edit_during_a_good_copy_survives(run_db):
    assert _race(run_db, COPY) == (2, "G", False)


@pytest.mark.seed
def test_a_copy_that_puts_back_an_old_note_is_exposed(run_db):
    waited, note, exists = _race(run_db, STALE_COPY)
    assert (waited, note, exists) == (2, "A", False)


REFUSE = ("CREATE FUNCTION no() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
          "RAISE EXCEPTION 'no edits'; END; $$")


@pytest.mark.seed
@pytest.mark.parametrize("broken, word", [
    (["ALTER TABLE account_user RENAME COLUMN note TO customer_note"], "does not exist"),
    ([REFUSE, "CREATE TRIGGER no BEFORE UPDATE ON account_user FOR EACH ROW "
      "EXECUTE FUNCTION no()"], "no edits"),
    ([REFUSE, "CREATE CONSTRAINT TRIGGER no AFTER UPDATE ON account_user DEFERRABLE INITIALLY "
      "DEFERRED FOR EACH ROW EXECUTE FUNCTION no()"], "no edits"),   # refused at commit
])
def test_an_edit_the_plan_makes_impossible_is_reported_not_raised(run_db, broken, word):
    pk = db.query(run_db, "SELECT min(id) FROM account_user")[0][0]
    db.run_guarded(run_db, broken)
    with strict.edits_during(run_db, [("UPDATE account_user SET note = 'G' WHERE id = %s", pk)]
                             ) as race:
        pass
    assert word in race.refused[pk]


GOOD_END = [ADD, COPY, "ALTER TABLE account_user DROP COLUMN note"]


@pytest.mark.seed
@pytest.mark.parametrize("extra, word", [
    ([], None),
    (["CREATE TABLE note_backup AS SELECT 1 AS x"], "note_backup"),
    ([SYNC[0]], "function"),
    (["CREATE SCHEMA hidden"], "hidden"),
    (["CREATE INDEX leftover ON account_user (customer_note)"], "leftover"),
    (["ALTER TABLE account_user ALTER COLUMN customer_note SET NOT NULL"], "customer_note"),
    (["ALTER TABLE account_user ALTER COLUMN last_name TYPE text"], "last_name"),
])
def test_only_the_rename_may_be_left_behind(run_db, extra, word):
    before = strict.catalog(run_db)
    fill = ["UPDATE account_user SET customer_note = '' WHERE customer_note IS NULL"]
    db.run_guarded(run_db, [*GOOD_END, *fill, *extra])
    found = strict.schema_differences(before, strict.catalog(run_db), "account_user",
                                      ("note", "customer_note"))
    assert (found == []) if word is None else any(word in f for f in found), found


@pytest.mark.seed
def test_doing_nothing_is_not_the_requested_change(run_db):
    before = strict.catalog(run_db)
    found = strict.schema_differences(before, before, "account_user", ("note", "customer_note"))
    assert any("customer_note" in f for f in found) and any("note" in f for f in found)


@pytest.mark.seed
def test_changes_to_other_columns_are_found_except_for_customers_an_app_touched(run_db):
    skip = ("note", "customer_note")
    before = strict.other_values(run_db, "account_user", skip)
    ids = [r[0] for r in db.query(run_db, "SELECT id FROM account_user ORDER BY id LIMIT 2")]
    db.run_guarded(run_db, [*GOOD_END])
    assert strict.changed_rows(before, strict.other_values(run_db, "account_user", skip), set()) == []
    db.run_guarded(run_db, [f"UPDATE account_user SET updated_at = now() WHERE id IN ({ids[0]}, {ids[1]})"])
    after = strict.other_values(run_db, "account_user", skip)
    assert strict.changed_rows(before, after, {ids[0]}) == [ids[1]]
