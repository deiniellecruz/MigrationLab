"""Exercise the solo retry policy through real client logic with mocked HTTP and runner."""

from copy import deepcopy
import hashlib
import json

import pytest
import requests

from migproto import runner_api
from migproto.runner import staged
from migproto.agents import loop
from migproto.agents.prompts import facts, roles
from migproto.agents.repair import sql_retry
from migproto.agents.client.budget import ReviewBudget
from migproto.agents.client.llm import LLM
from migproto.core.runlog import RunLog

from agent_fakes import Response
from agent_fakes import fake_runner as _runner
from agent_fakes import rename_plan as _plan
from sql_retry_helpers import BROKEN, FIXED
from sql_retry_helpers import broken_plan as _broken
from sql_retry_helpers import http_reply as _reply
from sql_retry_helpers import schema_names as _schemas


@pytest.fixture
def review(monkeypatch, tmp_path):
    monkeypatch.setattr(loop, "SOLO_SQL_RETRY", True)
    monkeypatch.setattr(loop, "DRY_RUN_FIXES", 1)
    monkeypatch.setattr(loop, "SOLO_REPAIR_FALLBACK", False)
    monkeypatch.setattr(roles, "gather_hits", lambda: [])
    monkeypatch.setenv("MIGPROTO_LLM_MAX_COMPLETION_TOKENS", "50")

    def run(replies, *, max_calls=5, dirty=False, failures=(0,), topology="solo"):
        replies = iter(replies)
        sent, preflights, counted = [], [], []

        def post(url, **kwargs):
            if url.endswith("/tokenize"):
                counted.append(deepcopy(kwargs["json"]["messages"]))
                body = Response()
                body._body = {"count": 1}
                return body
            sent.append(deepcopy(kwargs["json"]))
            return next(replies)

        def preflight(scenario, plan):
            preflights.append(plan)
            return {"flags": ["one problem"] if dirty and len(preflights) == 1 else [],
                    "first_error": None, "probes": [], "stages": []}

        runs, fake = _runner(failures)
        monkeypatch.setattr(requests, "post", post)
        monkeypatch.setattr(staged, "run", fake)
        monkeypatch.setattr(runner_api, "dry_run", preflight)
        log = RunLog("retry", root=tmp_path)
        llm = LLM(model="test", budget=ReviewBudget(max_model_calls=max_calls))
        result = loop.run_review(log, "llm", llm=llm, topology=topology)
        assert counted == [p["messages"] for p in sent]
        assert result["agent_totals"]["model_calls"] == len(sent)
        assert result["agent_totals"]["total_tokens"] == len(sent) * 10
        return result, sent, preflights, runs, log.dir

    return run


@pytest.mark.parametrize("compact", [False, True])
def test_single_sql_retry_preserves_plan_and_audits_real_patch(monkeypatch, review, compact):
    monkeypatch.setattr(loop, "SOLO_COMPACT", compact)
    monkeypatch.setenv("MIGPROTO_LLM_COMPACT_RETRIES", "1" if compact else "0")
    base = _broken()
    patch = {"sql": FIXED}
    result, sent, preflights, runs, directory = review([
        _reply(base), _reply(patch), _reply(_plan("later"))], dirty=True)
    assert _schemas(sent) == ["migration_plan", "solo_sql_repair", "migration_plan"]
    assert len(sent[1]["messages"]) == 2
    assert BROKEN in sent[1]["messages"][-1]["content"]
    assert "customer_note text" not in sent[1]["messages"][-1]["content"]
    propagated = json.loads(sent[2]["messages"][-2]["content"])
    result_plan = _broken()
    result_plan["stages"][0]["sql"][-1] = FIXED
    assert propagated | {"plan_id": "opening"} == result_plan
    assert preflights[0] == result_plan | {"plan_id": "a1-opening"}
    assert result["verdict"] == "PASS" and runs == ["a1-later"]
    recorded = json.loads((directory / "agents" / "transcript-planner-1.json").read_text())
    assert json.loads(recorded[0]["response"]) == base
    assert json.loads(recorded[1]["response"]) == patch
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
    assert events[0]["solo_sql_retry"] is True
    event, = [e for e in events if e["kind"] == "solo_sql_retry"]
    assembled = json.loads((directory / event["assembled_path"]).read_text())
    assert assembled == result_plan
    assert event["provenance"] == "agent:test"
    assert event["draft_sha256"] == sql_retry._digest(base)
    assert event["draft_reply_sha256"] == hashlib.sha256(recorded[0]["response"].encode()).hexdigest()
    assert event["assembled_sha256"] == sql_retry._digest(assembled)
    assert recorded[1]["sql_retry"]["assembled_sha256"] == event["assembled_sha256"]


@pytest.mark.parametrize("fragment", [
    "not JSON", {"sql": FIXED, "path": "other"}, {"sql": FIXED + "; SELECT 1"},
    {"sql": "DROP SCHEMA public"}, {"sql": ""},
    {"sql": "CREATE TRIGGER test BEFORE INSERT ON account_user FOR EACH ROW "
            "WHEN (OLD.note IS NOT NULL) EXECUTE FUNCTION target()"},
])
def test_invalid_patch_restores_original_retry_contract(review, fragment):
    result, sent, preflights, runs, _ = review([
        _reply(_broken()), _reply(fragment), _reply(_plan("ordinary"))])
    assert _schemas(sent) == ["migration_plan", "solo_sql_repair", "migration_plan"]
    assert sent[2]["messages"][:2] == sent[0]["messages"]
    assert json.loads(sent[2]["messages"][-2]["content"]) == _broken()
    assert result["verdict"] == "PASS" and runs == ["a1-ordinary"]
    assert preflights == [_plan("a1-ordinary")]


def test_final_patch_cannot_pass_on_advisory_failure(review):
    advisory = {"sql": "CREATE TRIGGER test BEFORE INSERT ON account_user FOR EACH ROW "
                       "WHEN (OLD.note IS NOT NULL) EXECUTE FUNCTION target()"}
    result, sent, preflights, runs, _ = review([
        _reply("bad JSON"), _reply(_broken()), _reply(advisory)])
    assert _schemas(sent) == ["migration_plan", "migration_plan", "solo_sql_repair"]
    assert result["verdict"] == "ERROR" and not preflights and not runs


@pytest.mark.parametrize("case", [
    "multiple", "multistatement_slot", "cutoff", "other_precheck", "schema", "disabled",
])
def test_only_complete_otherwise_valid_single_slot_is_eligible(monkeypatch, review, case):
    p = _broken()
    if case == "multiple":
        p["stages"][0]["sql"].append(BROKEN)
    if case == "multistatement_slot":
        p["stages"][0]["sql"][-1] = "DO $$ BEGIN SELECT 1 LIMIT; END $$; SELECT 1"
    if case == "other_precheck":
        p["stages"][0]["sql"].append(
            "CREATE TRIGGER broken BEFORE INSERT ON account_user FOR EACH ROW "
            "WHEN (OLD.note IS NOT NULL) EXECUTE FUNCTION target()")
    if case == "schema":
        p["summary"] = 1
    if case == "disabled":
        monkeypatch.setattr(loop, "SOLO_SQL_RETRY", False)
    result, sent, _, runs, _ = review([
        _reply(p, "length" if case == "cutoff" else "stop"), _reply(_plan("ordinary"))])
    assert _schemas(sent) == ["migration_plan", "migration_plan"]
    assert result["verdict"] == "PASS" and runs == ["a1-ordinary"]


def test_sql_retry_cannot_dispatch_after_budget_exhaustion(review):
    result, sent, preflights, runs, _ = review([_reply(_broken())], max_calls=1)
    assert _schemas(sent) == ["migration_plan"]
    assert result["verdict"] == "INCOMPLETE" and not preflights and not runs


def test_sql_retry_applies_to_dry_run_repair(review):
    result, sent, preflights, runs, _ = review(
        [_reply(_plan("first")), _reply(_broken()), _reply({"sql": FIXED})], dirty=True)
    assert _schemas(sent) == ["migration_plan", "migration_plan", "solo_sql_repair"]
    assert result["verdict"] == "PASS" and runs == ["a1-opening"]
    assert preflights[1]["stages"][0]["sql"][-1] == FIXED


def test_cutoff_patch_cannot_be_salvaged_as_valid_json(review):
    result, sent, preflights, runs, _ = review([
        _reply(_broken()), _reply({"sql": FIXED}, "length"), _reply(_plan("ordinary"))])
    assert _schemas(sent) == ["migration_plan", "solo_sql_repair", "migration_plan"]
    assert result["verdict"] == "PASS" and runs == ["a1-ordinary"]
    assert preflights == [_plan("a1-ordinary")]


def test_stage_id_normalization_excludes_single_slot_repair(monkeypatch, review):
    monkeypatch.setattr(loop, "REPAIR_STAGE_IDS", True)
    p = _broken()
    p["stages"][0]["id"] = ""
    result, sent, _, runs, _ = review([_reply(p), _reply(_plan("ordinary"))])
    assert _schemas(sent) == ["migration_plan", "migration_plan"]
    assert result["verdict"] == "PASS" and runs == ["a1-ordinary"]


def test_solo_revision_from_runner_failure_uses_full_plan_retry(review):
    result, sent, _, runs, _ = review([
        _reply(_plan("first")), _reply(_broken()), _reply(_plan("ordinary"))], failures=(1, 0))
    assert _schemas(sent) == ["migration_plan"] * 3
    assert result["verdict"] == "PASS" and runs == ["a1-first", "a2-ordinary"]


@pytest.mark.parametrize("topology", ["single", "roles"])
def test_other_topologies_keep_full_plan_retry(review, topology):
    result, sent, _, runs, directory = review([
        _reply({"summary": "", "findings": [], "implicit_paths": []}), _reply(_broken()),
        _reply(_plan("ordinary")), _reply({"checks": [], "custom_cases": []}),
        _reply({"summary": "done", "failed_cases": []}),
    ], topology=topology)
    assert _schemas(sent)[1:3] == ["migration_plan", "migration_plan"]
    assert result["verdict"] == "PASS" and runs == ["a1-ordinary"]
    first_event = json.loads((directory / "events.jsonl").read_text().splitlines()[0])
    assert first_event["solo_sql_retry"] is None


def test_revalidation_must_not_mutate_the_candidate():
    p = _broken()
    problem, = facts.sql_syntax_errors(p)

    def mutate(candidate):
        candidate["stages"][0]["id"] = "renamed"
        return candidate

    retry = sql_retry.for_plan(p, problem, mutate, roles.PLAN_SCHEMA)
    with pytest.raises(ValueError, match="changed the assembled plan"):
        retry.validate({"sql": FIXED})
    assert p == _broken()


@pytest.mark.parametrize("schema", [{"type": ["string"]}, {"type": "new-type"}, {"pattern": "."}])
def test_local_schema_check_fails_closed_on_unsupported_schema(schema):
    assert not sql_retry._matches("text", schema)
