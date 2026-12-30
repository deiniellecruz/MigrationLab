"""The dry run of the move-columns case: it also looks at the new table."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from migproto.dry_run import preflight

from move_plan import GOOD, SQL, changed

pytestmark = pytest.mark.seed
FOLDER = Path(__file__).resolve().parents[2] / "research/scenarios/proposals/strict/move-columns"


@pytest.fixture
def flags(monkeypatch):
    monkeypatch.setattr(preflight, "FACTS", True)
    monkeypatch.setattr(preflight, "INSERTS", True)
    monkeypatch.setattr(preflight, "manage", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(preflight, "model_columns", lambda version, table, *a: frozenset(
        {"user_id", "note", "language_code"} if table != "account_user" else {"id", "email"}))

    def go(plan):
        report = preflight.dry_run("move-columns", plan)
        return report["flags"], report
    return go


def test_the_good_plan_raises_no_flag(flags):
    found, report = flags(GOOD)
    assert found == [] and report["first_error"] is None
    assert any("account_customerprofile" in w["write"] for p in report["probes"]
               for w in p["writes"])


def test_the_swarm_can_rank_and_remember_a_real_dry_run(flags):
    """The two halves together: what the dry run writes is what the swarm reads."""
    from migproto.agents.topologies import swarm
    _, report = flags(GOOD)
    entry = {"key": "k", "plan": GOOD, "report": report, "votes": 1, "planners": [1]}
    assert [c["key"] for c in swarm.rank([entry], set())] == ["k"]
    assert swarm.shortlist([entry], set()) and swarm.render_trail([swarm.trail_entry(entry)])


@pytest.mark.parametrize("name, word", [
    ("copy-once-no-sync", "old version"),
    ("sync-one-way", "new version"),
    ("triggers-without-end", "stack depth"),
    ("old-language-still-required", "null value"),
    ("forgets-deletions", "foreign key"),
    ("copy-only-with-note", "customers"),
])
def test_what_one_session_can_see_is_flagged(flags, name, word):
    found, _ = flags(json.loads((FOLDER / f"{name}.json").read_text()))
    assert any(word in f for f in found), found


def test_a_missing_or_incomplete_new_table_is_flagged(flags):
    first = SQL["expand"][0].replace("note text, ", "")
    found, _ = flags(changed(expand=[first], backfill=[
        "INSERT INTO account_customerprofile (user_id, language_code) "
        "SELECT id, language_code FROM account_user"], contract=SQL["contract"][-1:]))
    assert any("['note']" in f and "account_customerprofile" in f for f in found), found
    nothing, _ = flags(changed(expand=["ALTER TABLE account_user ADD COLUMN x int"], backfill=[
        "UPDATE account_user SET x = 1"], contract=SQL["contract"][-1:]))
    assert any("account_customerprofile" in f for f in nothing), nothing


def test_other_cases_do_not_look_at_it(flags):
    report = preflight.dry_run("drop-column", json.loads(json.dumps(
        {"plan_id": "p", "stages": [{"id": "d", "kind": "deploy_new"},
                                    {"id": "r", "kind": "retire_old"},
                                    {"id": "c", "kind": "sql", "phase": "contract", "sql": [
                                        "ALTER TABLE account_user DROP COLUMN note"]}]})))
    assert "customerprofile" not in json.dumps(report)
