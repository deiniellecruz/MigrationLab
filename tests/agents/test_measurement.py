"""Token accounting, stage-id repair, stall stop and optional tester cases."""

import json

import pytest
import requests

from migproto.definitions import plans
from migproto.runner import staged
from migproto.agents import loop
from migproto.agents.prompts import facts, roles
from migproto.agents.client.budget import ReviewBudget
from migproto.agents.client.llm import LLM
from migproto.core.runlog import RunLog

from agent_fakes import FakeLLM, Response
from agent_fakes import fake_runner as _runner
from agent_fakes import rename_plan as _plan


def test_usage_details_and_stop_reason_are_recorded(monkeypatch):
    r = Response('{"ok": true}', usage={
        "prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18,
        "prompt_tokens_details": {"cached_tokens": 6},
        "completion_tokens_details": {"reasoning_tokens": 5}})
    r._body["choices"][0]["finish_reason"] = "stop"
    monkeypatch.setattr(requests, "post", lambda *a, **k: r)
    budget, transcript = ReviewBudget(), []
    LLM(model="m", budget=budget).chat_json("s", "u", transcript)
    snap = budget.snapshot()
    assert (snap["cached_prompt_tokens"], snap["reasoning_tokens"]) == (6, 5)
    assert snap["cached_reported_calls"] == snap["reasoning_reported_calls"] == 1
    assert snap["total_tokens"] == 18 and snap["unmetered_calls"] == 0
    assert transcript[0]["finish_reason"] == "stop"


def test_missing_details_are_not_reported_as_zero():
    budget = ReviewBudget()
    budget.begin_call()
    budget.finish_call({"prompt_tokens": 1, "completion_tokens": 1,
                        "prompt_tokens_details": None}, 1.0)
    assert budget.cached_reported_calls == 0 and budget.unmetered_calls == 0


def test_timed_out_calls_are_counted_as_unmetered(monkeypatch):
    def fail(*a, **k):
        raise requests.Timeout("late")
    monkeypatch.setattr(requests, "post", fail)
    budget = ReviewBudget(max_model_calls=3)
    with pytest.raises(Exception, match="request failed"):
        LLM(model="m", budget=budget).chat_json("s", "u", [])
    assert budget.unmetered_calls == 3 and budget.total_tokens == 0


def test_cut_off_reply_keeps_its_usage_and_stop_reason(monkeypatch):
    r = Response(None, usage={"total_tokens": 7})
    r._body["choices"][0]["finish_reason"] = "length"
    monkeypatch.setattr(requests, "post", lambda *a, **k: r)
    transcript = []
    with pytest.raises(Exception, match="empty message.content"):
        LLM(model="m", budget=ReviewBudget()).chat_json("s", "u", transcript, retries=0)
    assert transcript[0]["finish_reason"] == "length"
    assert transcript[0]["usage"] == {"total_tokens": 7}


def _ids(*ids):
    p = _plan()
    for st, sid in zip(p["stages"], ids):
        st["id"] = sid
    return p


@pytest.mark.parametrize("ids,expected", [
    (("a", "a", "r"), ["a", "a_2", "r"]),
    (("", "d", "r"), ["expand_1", "d", "r"]),
    (("a", "a", "a_2"), ["a", "a_3", "a_2"]),       # never collides with a later id
    (("a", "b", "c"), ["a", "b", "c"]),
])
def test_stage_ids_are_repaired_without_touching_anything_else(ids, expected):
    p, seen = _ids(*ids), []
    before = [{k: v for k, v in st.items() if k != "id"} for st in p["stages"]]
    facts.plan_validator(facts.for_scenario("rename-note", roles.SEARCH_ROOTS), seen.append)(p)
    assert [st["id"] for st in p["stages"]] == expected
    assert [{k: v for k, v in st.items() if k != "id"} for st in p["stages"]] == before
    assert bool(seen) == (list(ids) != expected)


def test_runner_and_default_validator_stay_strict():
    with pytest.raises(plans.PlanError, match="unique"):
        plans.validate_plan(_ids("a", "a", "r"))
    with pytest.raises(plans.PlanError, match="unique"):
        facts.plan_validator(facts.for_scenario("rename-note", roles.SEARCH_ROOTS))(
            _ids("a", "a", "r"))


def _review(monkeypatch, tmp_path, failures, topology="roles"):
    monkeypatch.setattr(roles, "gather_hits", lambda *a, **k: [])
    runs, fake = _runner(failures)
    monkeypatch.setattr(staged, "run", fake)
    llm = FakeLLM(ReviewBudget(max_revisions=5, max_model_calls=60, max_total_tokens=10**6))
    log = RunLog("test", root=tmp_path)
    result = loop.run_review(log, "llm", llm=llm, request={
        "change": {"description": "rename note"}, "agent_topology": topology})
    return result, runs, [json.loads(line) for line in (log.dir / "events.jsonl").open()]


@pytest.mark.parametrize("failures,attempts", [
    ([5, 5, 6, 0], 3),          # two attempts no better than the first: stop
    ([5, 6, 4, 4, 0], 5),       # attempt 3 improves, so the count starts again
])
def test_stall_stop(monkeypatch, tmp_path, failures, attempts):
    monkeypatch.setattr(loop, "STALL_STOP", 2)
    result, runs, _ = _review(monkeypatch, tmp_path, failures)
    assert len(runs) == attempts
    if attempts == 3:
        assert result["verdict"] == "FAIL" and "no progress" in result["reason"]


def test_stall_stop_is_off_by_default(monkeypatch, tmp_path):
    result, runs, _ = _review(monkeypatch, tmp_path, [5, 5, 5, 5, 0])
    assert result["verdict"] == "PASS" and len(runs) == 5


def test_tester_cases_can_be_turned_off(monkeypatch, tmp_path):
    monkeypatch.setattr(loop, "TESTER_CASES", False)
    result, _, events = _review(monkeypatch, tmp_path, [0])
    assert result["verdict"] == "PASS"
    assert not [e for e in events if e["kind"] == "proposal" and e["role"] == "tester"]
    config = next(e for e in events if e["kind"] == "agent_config")
    assert config["tester_cases"] is False and config["repair_stage_ids"] is True
