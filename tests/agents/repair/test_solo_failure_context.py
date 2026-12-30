"""Optional failure context in a solo dry-run repair: real client logic, mocked HTTP and runner."""

from copy import deepcopy
import json

import pytest
import requests

from migproto import evals, runner_api
from migproto.dry_run import failure_context
from migproto.runner import staged
from migproto.agents import loop
from migproto.agents.prompts import roles
from migproto.agents.repair import context_tool
from migproto.agents.topologies import solo
from migproto.agents.client.budget import ReviewBudget
from migproto.agents.client.llm import LLM
from migproto.core.runlog import RunLog

from agent_fakes import fake_runner as _runner
from agent_fakes import rename_plan as _plan
from sql_retry_helpers import FIXED
from sql_retry_helpers import broken_plan as _broken
from sql_retry_helpers import http_reply as _reply
from sql_retry_helpers import schema_names as _schemas

SNAPSHOT = {"version": failure_context.VERSION, "status": "available", "stage": "e",
            "constraints": [{"name": "snapshot_only_key", "kind": "unique", "columns": ["b", "a"]}],
            "indexes": [], "truncated": False}
LOOKUP = {"response": context_tool.REQUEST}
CHOICE = "solo_failure_context_choice"


def _wrap(plan):
    return {"response": plan}


@pytest.fixture
def review(monkeypatch, tmp_path):
    monkeypatch.setattr(loop, "SOLO_FAILURE_CONTEXT", True)
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", False)
    monkeypatch.setattr(loop, "SOLO_REPAIR_FALLBACK", False)
    monkeypatch.setattr(loop, "DRY_RUN_FIXES", 1)
    monkeypatch.setattr(roles, "gather_hits", lambda: [])
    monkeypatch.setenv("MIGPROTO_LLM_MAX_COMPLETION_TOKENS", "50")

    def run(replies, *, max_calls=8, failures=(0,), snapshot=SNAPSHOT):
        replies = iter(replies)
        sent, plans, sinks = [], [], []

        def post(url, **kwargs):
            if url.endswith("/tokenize"):
                body = _reply({})
                body._body = {"count": 1}
                return body
            sent.append(deepcopy(kwargs["json"]))
            return next(replies)

        def dry_run(scenario, plan, **kwargs):
            plans.append(deepcopy(plan))
            sinks.append("failure_context_sink" in kwargs)
            if len(plans) > 1:
                return {"stages": [], "probes": [], "first_error": None, "flags": []}
            if sinks[-1]:
                kwargs["failure_context_sink"].append(deepcopy(snapshot))
            return {"stages": [], "probes": [], "first_error": {"stage": "e", "error": "duplicate"}}

        runs, fake = _runner(failures)
        monkeypatch.setattr(requests, "post", post)
        monkeypatch.setattr(staged, "run", fake)
        monkeypatch.setattr(runner_api, "dry_run", dry_run)
        log = RunLog("context", root=tmp_path)
        llm = LLM(model="test", budget=ReviewBudget(max_model_calls=max_calls))
        result = loop.run_review(log, "llm", llm=llm, topology="solo")
        events = [json.loads(x) for x in (log.dir / "events.jsonl").read_text().splitlines()]
        assert result["agent_totals"]["model_calls"] == len(sent)
        return result, sent, plans, sinks, runs, events, log.dir

    return run


def _lookups(events):
    return [e for e in events if e.get("name") == "inspect_failed_sql"]


def test_direct_plan_needs_no_extra_call_and_never_shows_the_facts(review):
    result, sent, plans, sinks, runs, events, directory = review([
        _reply(_plan("opening")), _reply(_wrap(_plan("fix")))])
    assert _schemas(sent) == ["migration_plan", CHOICE]
    assert "snapshot_only_key" not in json.dumps(sent)
    assert result["verdict"] == "PASS" and runs == ["a1-fix"] and sinks == [True, False]
    assert result["agent_totals"]["valid_proposals"] == 2
    assert json.loads((directory / "agents/planner-1-preflight.json").read_text()) == _plan("fix")
    assert not _lookups(events)
    assert events[0]["solo_failure_context"] is True
    assert events[0]["solo_failure_context_version"] == failure_context.VERSION


@pytest.mark.parametrize("compact", [False, True])
def test_lookup_adds_one_call_and_leaves_no_trace_in_later_requests(monkeypatch, review, compact):
    monkeypatch.setattr(loop, "SOLO_COMPACT", compact)
    result, sent, _, _, runs, events, directory = review([
        _reply(_plan("opening")), _reply(LOOKUP), _reply(_plan("fix")), _reply(_plan("later"))],
        failures=(1, 0))
    assert _schemas(sent) == ["migration_plan", CHOICE, "migration_plan", "migration_plan"]
    assert "snapshot_only_key" not in json.dumps(sent[1])
    assert "snapshot_only_key" in sent[2]["messages"][-1]["content"]
    assert json.loads(sent[2]["messages"][-2]["content"]) == LOOKUP
    assert "_artifact_path" not in json.dumps(sent)
    later = json.dumps(sent[3])
    for text in ("snapshot_only_key", "inspect_failed_sql", "response wrapper"):
        assert text not in later
    assert sent[3]["messages"][0]["content"] == solo.SYSTEM
    if not compact:
        assert [m["role"] for m in sent[3]["messages"]] == [
            "system", *["user", "assistant"] * 2, "user"]
        assert json.loads(sent[3]["messages"][4]["content"])["plan_id"] == "fix"
    assert result["verdict"] == "PASS" and runs == ["a1-fix", "a2-later"]
    assert result["agent_totals"]["valid_proposals"] == 3

    event, = _lookups(events)
    assert event["attempt"] == 1 and event["plan_id"] == "a1-opening" and event["stage"] == "e"
    assert json.loads((directory / event["snapshot_path"]).read_text()) == SNAPSHOT
    records = json.loads((directory / "agents/transcript-planner-1-preflight.json").read_text())
    assert [json.loads(r["response"]) for r in records] == [LOOKUP, _plan("fix")]
    assert [r["messages"] for r in records] == [sent[1]["messages"], sent[2]["messages"]]
    assert all(bool(r.get("history_compaction")) == compact for r in records)
    assert json.loads((directory / "agents/planner-1-preflight.json").read_text()) == _plan("fix")

    saved = evals.read_review(directory)
    calls = {c["id"]: c for c in saved["calls"]}
    assert calls["planner-1-preflight#1"]["outcome"] == "context_request"
    assert calls["planner-1-preflight#1"]["dry_run"] is None
    assert calls["planner-1-preflight#2"]["dry_run"] == {"problems": []}
    assert evals.score(saved)["usable_first_replies"] == 1.0
    assert saved["settings"]["solo_failure_context"] is True


def test_sql_retry_still_repairs_one_statement_inside_the_wrapper(monkeypatch, review):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", True)
    result, sent, plans, _, runs, events, _ = review([
        _reply(_plan("first")), _reply(_wrap(_broken())), _reply({"sql": FIXED})])
    assert _schemas(sent) == ["migration_plan", CHOICE, "solo_sql_repair"]
    assert result["verdict"] == "PASS" and runs == ["a1-opening"]
    assert plans[1]["stages"][0]["sql"][-1] == FIXED
    assert len([e for e in events if e["kind"] == "solo_sql_retry"]) == 1


def test_unwrapped_request_is_an_invalid_reply_not_a_lookup(review):
    result, sent, _, _, runs, events, _ = review([
        _reply(_plan("opening")), _reply(context_tool.REQUEST), _reply(_wrap(_plan("fix")))])
    assert _schemas(sent) == ["migration_plan", CHOICE, CHOICE]
    assert "exactly one response object" in sent[2]["messages"][-1]["content"]
    assert not _lookups(events) and runs == ["a1-fix"]
    assert result["agent_totals"]["valid_proposals"] == 2


def test_final_advisory_miss_is_unwrapped_before_the_dry_run(review):
    _, sent, plans, _, runs, _, _ = review([
        _reply(_plan("first")), *[_reply(_wrap(_broken())) for _ in range(3)]])
    assert _schemas(sent) == ["migration_plan", *[CHOICE] * 3]
    assert plans[1] == _broken() | {"plan_id": "a1-opening"} and runs == ["a1-opening"]


@pytest.mark.parametrize("failed", [0, 1, 2])
def test_lookup_adds_only_its_own_call_to_the_shared_retry_allowance(review, failed):
    # Three ordinary calls plus the lookup, wherever the failures fall; the spare is never sent.
    result, sent, plans, _, runs, events, _ = review([
        _reply(_plan("opening")), *[_reply("bad JSON")] * failed, _reply(LOOKUP),
        *[_reply("bad JSON")] * (3 - failed), _reply(_plan("spare"))])
    assert _schemas(sent) == ["migration_plan", *[CHOICE] * (failed + 1),
                              *["migration_plan"] * (3 - failed)]
    assert len(_lookups(events)) == 1 and len(plans) == 1
    assert [e["kind"] for e in events].count("preflight_fix_invalid") == 1
    assert result["verdict"] == "PASS" and runs == ["a1-opening"]


def test_http_error_before_the_lookup_also_costs_a_slot(review):
    fault = _reply("busy")
    fault.status_code, fault.text = 500, "busy"
    _, sent, _, _, _, _, _ = review([
        _reply(_plan("opening")), fault, _reply(LOOKUP), *[_reply("bad JSON")] * 2,
        _reply(_plan("spare"))])
    assert _schemas(sent) == ["migration_plan", *[CHOICE] * 2, *["migration_plan"] * 2]


def test_failed_sql_patch_before_the_lookup_is_not_offered_again(monkeypatch, review):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", True)
    _, sent, plans, _, runs, events, _ = review([
        _reply(_plan("first")), _reply(_wrap(_broken())), _reply({"sql": ""}), _reply(LOOKUP),
        _reply(_broken()), _reply({"sql": FIXED})])
    assert _schemas(sent) == ["migration_plan", CHOICE, "solo_sql_repair", CHOICE,
                              "migration_plan"]
    assert len(_lookups(events)) == 1
    # The last ordinary call: an advisory miss goes to the runner, as in any repair.
    assert plans[1] == _broken() | {"plan_id": "a1-opening"} and runs == ["a1-opening"]


def test_unspent_sql_patch_is_available_after_the_lookup(monkeypatch, review):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", True)
    _, sent, plans, _, _, _, _ = review([
        _reply(_plan("first")), _reply(LOOKUP), _reply(_broken()), _reply({"sql": FIXED})])
    assert _schemas(sent) == ["migration_plan", CHOICE, "migration_plan", "solo_sql_repair"]
    assert plans[1]["stages"][0]["sql"][-1] == FIXED


@pytest.mark.parametrize("again", [LOOKUP, context_tool.REQUEST])
def test_second_lookup_is_an_invalid_plan(review, again):
    result, sent, _, _, runs, events, _ = review([
        _reply(_plan("opening")), _reply(LOOKUP), _reply(again), _reply(_plan("fix"))])
    assert _schemas(sent) == ["migration_plan", CHOICE, "migration_plan", "migration_plan"]
    assert sent[3]["messages"][-1]["content"].startswith("The response was invalid")
    assert len(_lookups(events)) == 1 and runs == ["a1-fix"]
    assert result["agent_totals"]["valid_proposals"] == 2


def test_lookup_without_a_follow_up_is_a_missed_first_reply(monkeypatch, review):
    monkeypatch.setattr(loop, "SOLO_REPAIR_FALLBACK", True)
    # The gate is only an estimate; the enforced call limit refuses the follow-up.
    monkeypatch.setattr(context_tool, "can_offer", lambda llm, budget: True)
    result, sent, _, _, runs, _, directory = review(
        [_reply(_plan("opening")), _reply(LOOKUP)], max_calls=2)
    assert len(sent) == 2 and result["verdict"] == "PASS" and runs == ["a1-opening"]
    assert result["agent_totals"]["valid_proposal_rate"] == 0.5
    (directory / "summary.json").write_text(json.dumps(result))
    got = evals.score(evals.read_review(directory))
    assert got["usable_first_replies"] == 0.5 and got["context_lookups"] == 1


@pytest.mark.parametrize("fallback", [True, False])
def test_refused_follow_up_keeps_the_budget_and_fallback_rules(monkeypatch, review, fallback):
    monkeypatch.setattr(loop, "SOLO_REPAIR_FALLBACK", fallback)
    result, sent, plans, _, runs, events, directory = review([
        _reply(_plan("opening")), _reply("bad JSON"), _reply("bad JSON"), _reply(LOOKUP)],
        max_calls=4)
    assert len(sent) == 4 and len(plans) == 1 and len(_lookups(events)) == 1
    assert result["verdict"] == ("PASS" if fallback else "INCOMPLETE")
    assert runs == (["a1-opening"] if fallback else [])
    assert not (directory / "agents/planner-1-preflight.json").exists()
    request = directory / "agents/context-request-planner-1-preflight.json"
    assert json.loads(request.read_text()) == context_tool.REQUEST


@pytest.mark.parametrize("case", ["off", "unavailable", "last_call"])
def test_ordinary_repair_when_nothing_can_be_offered(monkeypatch, review, case):
    if case == "off":
        monkeypatch.setattr(loop, "SOLO_FAILURE_CONTEXT", False)
    snapshot = {**SNAPSHOT, "status": "unavailable"} if case == "unavailable" else SNAPSHOT
    result, sent, _, sinks, runs, events, _ = review(
        [_reply(_plan("opening")), _reply(_plan("fix"))], snapshot=snapshot,
        max_calls=2 if case == "last_call" else 8)
    assert _schemas(sent) == ["migration_plan"] * 2
    assert sent[1]["messages"][0]["content"] == solo.SYSTEM
    assert "inspect_failed_sql" not in json.dumps(sent)
    assert sinks == [case == "unavailable", False]
    assert result["verdict"] == "PASS" and runs == ["a1-fix"]
    assert events[0]["solo_failure_context"] is (case != "off")


def test_system_prompt_replacement_still_matches_solo():
    assert context_tool.SYSTEM != solo.SYSTEM
