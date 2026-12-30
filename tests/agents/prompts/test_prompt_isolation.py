"""Rendered prompts for every scenario must not contain scripted answers or expected verdicts.

AGENTS.md: never expose proposals/scripted/**, proposals/manual/**, patches/ or examples/
outcomes to evaluated agents. This renders every role prompt of a full fake-model review
(both topologies, including the revision prompt) and searches it for those answers.
"""

import pytest
from prompt_helpers import FORBIDDEN_PATHS, CapturingLLM
from prompt_helpers import scripted_answers as _scripted_answers
from prompt_helpers import verdict_labels as _verdict_labels

from migproto.agents import loop
from migproto.agents.prompts import facts, roles
from migproto.core.runlog import RunLog
from migproto.definitions import scenarios
from migproto.runner import staged


@pytest.mark.parametrize("topology", ["roles", "single"])
@pytest.mark.parametrize("scenario_id", sorted(scenarios.SCENARIOS))
def test_rendered_prompts_contain_no_answers(monkeypatch, tmp_path, scenario_id, topology):
    monkeypatch.setattr(roles, "gather_hits", lambda *a, **k: [
        {"ref": "saleor/account/models.py:1", "line": "x", "context": "x = 1"}])

    def fake_run(log, plan, tests, provenance, keep_db=False, scenario=None):
        assert scenario == scenario_id
        assert "recommendation" not in plan       # agent-side field never reaches the runner
        log.check("runner-check", False, provenance="runner")
        return {"ok": False, "plan_id": plan["plan_id"], "halted": "fake", "stages": [],
                "failed_checks": [], "recommendation": "reject"}

    monkeypatch.setattr(staged, "run", fake_run)
    sc = scenarios.get(scenario_id)
    llm = CapturingLLM(next(iter(sc.variants)))
    result = loop.run_review(RunLog("t", root=tmp_path), "llm", llm=llm,
                             topology=topology, scenario=scenario_id)
    assert result["scenario"] == scenario_id
    assert len(result["attempts"]) == 2, result["reason"]   # the revision prompt was rendered
    rendered = "\n".join(llm.calls)
    for needle in FORBIDDEN_PATHS:
        assert needle not in rendered, needle
    for answer in _scripted_answers() | _verdict_labels():
        assert answer not in rendered, answer[:80]


def test_answer_corpus_is_not_empty():
    assert len(_scripted_answers()) > 40
    assert len(_verdict_labels()) > 40


def test_non_rename_contract_names_scenario_checks():
    sc = scenarios.get("add-required-column")
    text = facts.contract_text(sc)
    assert "marketing_opt_in" in text and "state_only" in text
    assert "retire_old" in text and "repeat_until_zero_rows" in text
    assert "exactly as written" in text
    only_apply = facts.contract_text(scenarios.get("add-table"))
    assert 'must set "migration": "apply"' in only_apply
