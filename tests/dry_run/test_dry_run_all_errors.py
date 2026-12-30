"""Optional: the dry run also tries the statements after the first error (needs local Postgres)."""
import pytest


from migproto.definitions import plans
from migproto.dry_run import preflight

from dry_run_plans import plan


@pytest.fixture
def every(monkeypatch):
    monkeypatch.setattr(preflight, "ALL_ERRORS", True)


BROKEN = plan("CREATE TABLE extra (id int)", "UPDATE account_user SET nope = 1",
              "UPDATE account_user SET note = missing_column", later=["UPDATE account_user SET also_missing = 1"])


@pytest.mark.seed
def test_later_mistakes_are_reported_with_their_place(every):
    report = preflight.dry_run("rename-note", BROKEN)
    assert "nope" in report["first_error"]["error"]
    assert [(e["stage"], e["statement"]) for e in report["more_errors"]] == [
        ("expand", 3), ("drop", 1)]                 # not "extra already exists", not the first again
    assert "missing_column" in report["more_errors"][0]["error"]


@pytest.mark.seed
def test_off_by_default():
    assert "more_errors" not in preflight.dry_run("rename-note", BROKEN)


@pytest.mark.seed
@pytest.mark.saleor
def test_a_plan_that_runs_has_no_such_list(every):
    good = plan("CREATE TABLE extra (id int)")
    report = preflight.dry_run("rename-note", good)
    assert not (report["first_error"] or {}).get("stage") == "expand"
    assert "more_errors" not in report or report["first_error"]


def test_plans_may_have_as_many_statements_as_a_large_change_needs():
    big = plan(*["UPDATE account_user SET note = note"] * 60)
    big["stages"][:1] = [dict(big["stages"][0], id=f"s{i}") for i in range(20)]
    plans.validate_plan(big)
    with pytest.raises(plans.PlanError):
        plans.validate_plan(plan(*["UPDATE account_user SET note = note"] * 500))


@pytest.mark.seed
def test_a_slow_endless_stage_is_stopped(monkeypatch):
    monkeypatch.setattr(preflight, "REPEAT_LIMIT_S", 1)
    slow = plan("UPDATE account_user SET note = note WHERE pg_sleep(0.01) IS NOT NULL")
    slow["stages"][0]["repeat_until_zero_rows"] = True
    assert "still changing rows after 1 s" in preflight.dry_run("rename-note", slow)["first_error"]["error"]


def test_a_long_database_error_keeps_the_message_at_its_start():
    text = "column x does not exist\nQUERY: " + "SELECT 1, " * 300 + "\nPL/pgSQL function f() line 7"
    short = preflight._short(text)
    assert short.startswith("column x does not exist") and short.endswith("function f() line 7")
    assert len(short) <= preflight.ERROR_CHARS + 20


def test_a_long_traceback_keeps_its_end():
    text = "Traceback (most recent call last):\n" + "  File x\n" * 300 + "ProgrammingError: no column y"
    assert preflight._short(text).endswith("ProgrammingError: no column y")
    assert not preflight._short(text).startswith("Traceback")
