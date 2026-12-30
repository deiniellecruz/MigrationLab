"""The dry run with MIGPROTO_DRY_RUN_RACE=1: customers change while the copy stage runs."""


import pytest

from migproto.dry_run import preflight


pytestmark = pytest.mark.seed
@pytest.mark.parametrize("scenario", ["rename-note", "move-columns"])
@pytest.mark.parametrize("name", ["batched-trigger", "second-design"])
def test_good_plans_stay_clean(dry, scenario, name):
    report = dry(scenario, name)
    assert (report["first_error"], report["flags"]) == (None, [])
    assert report["race"]["interrupted"] in (True, False)


@pytest.mark.parametrize("scenario, name", [
    ("rename-note", "copy-overwrites-newer-note"), ("move-columns", "copy-overwrites-newer-value")])
def test_a_lost_edit_is_flagged_only_with_the_race(dry, monkeypatch, scenario, name):
    flags = dry(scenario, name)["flags"]
    assert any("while it ran" in f for f in flags), flags
    monkeypatch.setattr(preflight, "RACE", False)
    assert not any("while it ran" in f for f in dry(scenario, name)["flags"])


def test_other_cases_run_without_a_race(dry, monkeypatch):
    assert preflight.dry_run("shorten-note", {"plan_id": "p", "stages": [
        {"id": "e", "kind": "sql", "phase": "expand", "sql": ["ALTER TABLE account_user ADD x int"]},
        {"id": "d", "kind": "deploy_new", "migration": "state_only"},
        {"id": "r", "kind": "retire_old"}]}).get("race") is None
