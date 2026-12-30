"""Eval cases cut from saved reviews, and how a reply to one is graded. No model, no database."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "evaluation"))

import run_evals  # noqa: E402
from review_records import solo_run  # noqa: E402

from migproto import evals  # noqa: E402


def test_cases_are_the_moments_that_went_wrong(tmp_path):
    review = evals.read_review(solo_run(tmp_path)) | {"counted": True}
    review["settings"]["strict_rows"] = 100
    cases = run_evals.cut([review], per_kind=4)
    assert [(c["kind"], c["source"]) for c in cases] == [
        ("first plan", "planner-1#1"), ("unusable reply", "planner-1#2"),
        ("dry run problem", "planner-1-preflight#1"), ("failed run", "planner-2#1")]
    assert all(c["messages"] and c["scenario"] == "rename-note" for c in cases)
    assert [c["then"] for c in cases] == [
        "sql_does_not_parse", "dry run problem", "clean", "clean"]


def test_only_a_few_cases_per_kind_and_none_from_old_settings(tmp_path):
    review = evals.read_review(solo_run(tmp_path)) | {"counted": True}
    assert run_evals.cut([review], per_kind=4) == []        # not a strict review
    review["settings"]["strict_rows"] = 100
    many = [review | {"run_id": f"r{i}"} for i in range(9)]
    kinds = [c["kind"] for c in run_evals.cut(many, per_kind=2)]
    assert {k: kinds.count(k) for k in kinds} == {
        "first plan": 1, "unusable reply": 2, "dry run problem": 2, "failed run": 2}


def test_a_reply_is_graded_by_the_plan_rules_and_then_the_dry_run():
    reply = {"schema_valid": True, "seconds": 9.0, "usage": {"completion_tokens": 5}}
    seen = []

    def dry(scenario, plan):
        seen.append((scenario, plan))
        return {"first_error": None, "flags": ["note lost"]}
    row = run_evals.grade({"id": "a", "kind": "first plan", "scenario": "s"}, reply,
                          {"plan_id": "p", "recommendation": "reject"}, dry)
    assert row["result"] == "dry run problem" and row["problems"] == ["note lost"]
    assert seen == [("s", {"plan_id": "p"})]                # as the runner would get it
    row = run_evals.grade({"id": "a", "kind": "first plan", "scenario": "s"},
                          reply | {"schema_valid": False, "error": "syntax error"}, None, dry)
    assert row["result"] == "sql_does_not_parse" and len(seen) == 1


def test_the_summary_keeps_server_faults_out_of_the_rate():
    rows = [{"kind": "k", "scenario": "s", "result": r, "tokens": 10} for r in
            ("clean", "clean", "dry run problem", "server_fault")]
    assert run_evals.summary(rows) == [
        {"kind": "k", "scenario": "s", "clean": 2, "asked": 3, "server_faults": 1,
         "tokens_per_clean": 15}]


def test_one_review_gives_at_most_two_cases_of_a_kind(tmp_path):
    review = evals.read_review(solo_run(tmp_path))
    review["settings"]["strict_rows"] = 100
    fix = next(c for c in review["calls"] if c["step"] == "fix after dry run")
    review["calls"] = [fix | {"id": f"f{i}"} for i in range(5)]
    assert len(run_evals.cut([review], per_kind=4)) == 2


def test_sql_that_does_not_parse_is_named_so_even_without_a_retry():
    # With one attempt the client lets such a plan through as "advisory", as after a last retry.
    reply = {"schema_valid": True, "error": "advisory pre-check not met on the final retry: "
             "stage 's', sql[0]: PostgreSQL syntax error: syntax error at or near \";\""}
    row = run_evals.grade({"id": "a", "kind": "k", "scenario": "s"}, reply, {}, None)
    assert row["result"] == "sql_does_not_parse"


def test_the_reply_is_saved_so_a_clean_plan_can_be_run_later():
    reply = {"schema_valid": True, "response": '{"plan_id": "p"}'}
    row = run_evals.grade({"id": "a", "kind": "k", "scenario": "s"}, reply, {"plan_id": "p"},
                          lambda *_: {"first_error": None, "flags": []})
    assert row["result"] == "clean" and row["response"] == '{"plan_id": "p"}'
