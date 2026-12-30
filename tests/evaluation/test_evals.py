"""Reading saved reviews and scoring them. Synthetic run folders only."""
import json
from pathlib import Path

import pytest

from migproto import evals

from review_records import OTHER, PLAN, call, solo_run, write

@pytest.mark.parametrize("enabled", [None, False, True])
def test_review_preserves_opt_in_settings(tmp_path, enabled):
    run = write(tmp_path, {}, [])
    config_path = run / "events.jsonl"
    config = json.loads(config_path.read_text())
    keys = ("solo_repair_fallback", "dry_run_contract_writes", "dry_run_customer_events", "dry_run_move_locks",
            "dry_run_diagnose", "solo_failure_context")
    if enabled is not None:
        config.update(dict.fromkeys(keys, enabled))
        config_path.write_text(json.dumps(config) + "\n")
    settings = evals.read_review(run)["settings"]
    assert {key: settings[key] for key in keys} == dict.fromkeys(keys, enabled)


def test_every_way_a_call_can_go_wrong_has_one_plain_name():
    kinds = [
        (call(), "ok"),
        (call(False, "stage 's', sql[1]: PostgreSQL syntax error: syntax error at end"),
         "sql_does_not_parse"),
        (call(False, "stage s: sql must be 1..20 non-empty strings"), "over_size_limit"),
        (call(False, "stages must be a list of 1..12"), "over_size_limit"),
        (call(False, r"stage s: statement matches denylist pattern '\bDROP'"),
         "blocked_statement"),
        (call(False, "stage 's', sql[1]: this repeat_until_zero_rows backfill never reaches 0"),
         "endless_backfill"),
        (call(False, "plan must contain exactly one retire_old stage"), "breaks_plan_rule"),
        (call(False, "empty message.content", "length"), "ran_out_of_tokens"),
        (call(False, "Expecting ',' delimiter: line 20", "length"), "ran_out_of_tokens"),
        (call(False, "Expecting ',' delimiter: line 20"), "not_json"),
        (call(False, "request failed: HTTPConnectionPool(...)", None), "server_fault"),
        (call(False, "HTTP 500: Internal server error", None), "server_fault"),
        (call(True, "advisory pre-check not met on the final retry: stage 's'"),
         "ok"),
    ]
    assert [evals.outcome(c) for c, _ in kinds] == [k for _, k in kinds]


def test_a_review_lists_its_calls_in_order_with_the_dry_run_of_each_plan(tmp_path):
    review = evals.read_review(solo_run(tmp_path))
    assert [(c["role"], c["round"], c["step"]) for c in review["calls"]] == [
        ("planner", 1, "plan"), ("planner", 1, "plan"),
        ("planner", 1, "fix after dry run"), ("planner", 2, "plan")]
    assert [c["outcome"] for c in review["calls"]] == ["sql_does_not_parse", "ok", "ok", "ok"]
    # Only the reply that became the plan has a dry run.
    assert [c["dry_run"] and c["dry_run"]["problems"] for c in review["calls"]] == [
        None, ['column "x" does not exist'], [], []]


def test_a_swarm_call_is_matched_to_its_dry_run_by_the_plan(tmp_path):
    run = write(tmp_path, {
        "transcript-planner-1-1.json": [call()], "planner-1-1.json": PLAN,
        "transcript-planner-1-2.json": [call()], "planner-1-2.json": OTHER,
        "transcript-planner-1-2-repair-2.json": [call()], "planner-1-2-repair-2.json": PLAN,
        "swarm-1-1.json": {"planners": [1], "plan": PLAN,
                           "dry_run": {"first_error": None, "flags": ["leftover trigger"]}},
        "swarm-1-2.json": {"planners": [2], "plan": OTHER,
                           "dry_run": {"first_error": None, "flags": []}},
    }, [])
    calls = {(c["planner"], c["step"]): c for c in evals.read_review(run)["calls"]}
    assert calls[1, "plan"]["dry_run"]["problems"] == ["leftover trigger"]
    assert calls[2, "plan"]["dry_run"]["problems"] == []
    assert calls[2, "fix after dry run"]["dry_run"]["problems"] == ["leftover trigger"]


def test_an_unfinished_review_is_unfinished_not_failed(tmp_path):
    review = evals.read_review(write(tmp_path, {"transcript-planner-1.json": [call()]}, []))
    assert review["verdict"] is None
    assert evals.score(review)["passed"] is None


def test_scores_of_a_review(tmp_path):
    got = evals.score(evals.read_review(solo_run(tmp_path)))
    assert got["passed"] is True
    assert got["first_plan_passed"] is False
    assert got["plans_run"] == 2
    assert got["usable_first_replies"] == 2 / 3   # 3 requests, one needed a second reply
    assert got["clean_first_plans"] == 0.0        # round 1's plan, before any fix
    assert got["dry_run_missed"] == 1             # plan 1 ran clean, then failed the runner
    assert got["server_faults"] == 0
    assert got["ran_out_of_tokens"] == 0


def test_server_faults_are_not_held_against_the_model(tmp_path):
    run = write(tmp_path, {"transcript-planner-1.json": [
        call(False, "HTTP 500: x", None), call()], "planner-1.json": PLAN}, [])
    got = evals.score(evals.read_review(run))
    assert got["server_faults"] == 1
    assert got["usable_first_replies"] == 1.0


LOOKUP = call() | {"context_request": True}
FAULT = call(False, "HTTP 500: x", None)
BAD = call(False, "Expecting ',' delimiter: line 20")


@pytest.mark.parametrize("replies, verdict, usable", [
    ([LOOKUP], "INCOMPLETE", 0.0),          # follow-up refused: a plan was due and never came
    ([LOOKUP, call()], "PASS", 1.0),        # counted once, by the plan
    ([LOOKUP, BAD, call()], "PASS", 0.0),
    ([BAD, LOOKUP], "INCOMPLETE", 0.0),     # counted once, by the bad reply
    ([LOOKUP, FAULT], "INCOMPLETE", None),  # lost to the server
    ([LOOKUP], None, None),                 # still running
])
def test_a_lookup_leaves_one_first_plan_opportunity(tmp_path, replies, verdict, usable):
    run = write(tmp_path, {"transcript-planner-1-preflight.json": replies}, [],
                {"verdict": verdict})
    assert evals.score(evals.read_review(run))["usable_first_replies"] == usable


@pytest.mark.parametrize("enabled, expected", [(None, None), (False, None), (True, 1)])
def test_context_lookups_are_unknown_unless_enabled(tmp_path, enabled, expected):
    run = write(tmp_path, {}, [{"kind": "agent_config", "solo_failure_context": enabled},
                               {"kind": "tool", "name": "preflight"},
                               {"kind": "tool", "name": "inspect_failed_sql"}])
    path = run / "events.jsonl"
    path.write_text("\n".join(path.read_text().splitlines()[1:]) + "\n")   # keep one config
    assert evals.score(evals.read_review(run))["context_lookups"] == expected


def test_prompts_with_the_context_tool_never_become_eval_cases(tmp_path, monkeypatch):
    # `run_evals run` grades a bare plan, so an offer, its retry and the tool result do not fit.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts" / "evaluation"))
    import run_evals
    from migproto.agents.repair import context_tool

    def user(text):
        return [{"role": "user", "content": text}]

    offer = user(context_tool.offer("The dry run found a problem."))
    invalid = user("The response was invalid (x).")
    result = user(context_tool.facts_message({"status": "available"}))
    review = evals.read_review(solo_run(tmp_path))
    review["settings"]["strict_rows"] = 100
    fix = next(c for c in review["calls"] if c["step"] == "fix after dry run")
    review["calls"] = [
        fix | {"id": "lookup", "messages": offer, "outcome": "context_request"},
        fix | {"id": "wrapped plan", "messages": offer},
        fix | {"id": "wrapped retry", "reply": 2, "messages": offer + invalid},
        fix | {"id": "after lookup", "reply": 2, "messages": offer + result},
        fix | {"id": "retry after lookup", "reply": 3, "messages": offer + result + invalid},
        fix | {"id": "ordinary fix"},
        fix | {"id": "ordinary retry", "reply": 2, "messages": invalid}]
    assert [c["source"] for c in run_evals.cut([review], per_kind=1)] == [
        "ordinary retry", "ordinary fix"]   # and the skipped ones used up no quota


def test_unknown_stays_unknown(tmp_path):
    got = evals.score(evals.read_review(write(tmp_path, {}, [])))
    assert got["usable_first_replies"] is None
    assert got["clean_first_plans"] is None
    assert got["dry_run_missed"] is None


def test_runner_failures_get_plain_names():
    assert evals.failure_kinds(["stage.backfill.executes", "strict.rerun", "strict.row.4",
                                "strict.row.5", "case.old_smoke", "x.preservation.note",
                                "strict.lost_writes", "strict.longest_wait",
                                "stage.drop.preconditions", "retirement_gate"]) == [
        "SQL failed while running", "Stage is not safe to run twice",
        "A customer ended with wrong data", "An app operation failed",
        "Data not copied or not kept", "A customer's write was lost",
        "Customers waited too long", "Removed something too early"]
