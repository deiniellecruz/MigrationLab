"""What agents are told about the move-columns case."""

import re

import pytest

from migproto.runner import strict_move
from migproto.agents import loop
from migproto.agents.prompts import facts
from migproto.core.config import SEED_DB
from migproto.definitions.profile import profile_db

from strict_review_fixture import review  # noqa: F401 - fixture


def test_the_contract_says_how_both_versions_write_and_what_is_checked():
    text = facts.for_scenario("move-columns", []).contract
    assert "never names the two old columns" in text
    assert "account_customerprofile" in text and "language_code" in text
    assert "every model column" not in text       # the general sentence is wrong for these updates
    assert "one row for every customer" in text
    # Facts only: nothing that names the parts of a solution.
    assert not re.search(r"ON CONFLICT|CASCADE|SET DEFAULT|pg_trigger_depth|Ring twice", text)


def test_other_contracts_are_unchanged():
    text = facts.for_scenario("drop-column", []).contract
    assert "every model column" in text and "customerprofile" not in text


def test_the_search_covers_both_columns():
    assert set(facts.for_scenario("move-columns", []).search_terms) == {
        "note", "language_code", "account_customerprofile"}


@pytest.mark.parametrize("topology", ["solo", "swarm"])
def test_agents_get_this_cases_rules_and_no_answers(review, monkeypatch, topology):  # noqa: F811
    monkeypatch.setattr(loop, "STRICT", True)
    monkeypatch.setattr(loop, "STRICT_ROWS", 1234)
    result, prompts, seen, _ = review(topology, scenario="move-columns")
    assert seen[0] == {"strict": True, "rows": 1234, "seed": 0}, result["reason"]
    assert strict_move.rules(1234) in prompts
    assert "SECRET" not in prompts and "Ring twice" not in prompts


@pytest.mark.seed
def test_the_profile_describes_both_columns():
    from migproto.definitions import scenarios
    found = profile_db(SEED_DB, scenarios.get("move-columns").change)
    assert [c["column"] for c in found["columns"]] == ["note", "language_code"]
