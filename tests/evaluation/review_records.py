"""Synthetic saved-review records for evaluation tests."""

import json

PLAN = {"plan_id": "p1", "stages": []}
OTHER = {"plan_id": "p2", "stages": []}


def call(valid=True, error=None, finish="stop", seconds=10.0, out=100, attempt=0, response="{}"):
    return {"attempt": attempt, "messages": [{"role": "user", "content": "plan it"}],
            "response": response, "reasoning_content": "thinking", "seconds": seconds,
            "usage": {"prompt_tokens": 50, "completion_tokens": out, "total_tokens": 50 + out},
            "finish_reason": finish, "error": error, "schema_valid": valid}


def write(tmp_path, files, events, summary=None, run_id="20261225-000000-agent-loop-llm"):
    run = tmp_path / run_id
    (run / "agents").mkdir(parents=True)
    for name, data in files.items():
        (run / "agents" / name).write_text(json.dumps(data))
    base = {"timestamp": "2026-12-25T10:00:00.000+00:00", "t": 0.0}
    config = {"kind": "agent_config", "model": "qwen3.8-27b", "topology": "solo",
              "scenario": "rename-note", "preflight": True}
    (run / "events.jsonl").write_text(
        "\n".join(json.dumps(base | e) for e in [config, *events]) + "\n")
    if summary:
        (run / "summary.json").write_text(json.dumps(summary))
    return run


def result(n, ok, failed=(), halted=None):
    return {"attempt": n, "plan_id": f"p{n}", "ok": ok, "halted": halted,
            "failed_checks": list(failed)}


def solo_run(tmp_path):
    error = {"first_error": {"stage": "s", "error": 'column "x" does not exist'}, "flags": []}
    return write(tmp_path, {
        "transcript-planner-1.json": [
            call(False, "stage 's', sql[0]: PostgreSQL syntax error: near LIMIT"),
            call() | {"messages": [{"role": "assistant", "content": "{}"}, {
                "role": "user", "content": "The response was invalid (near LIMIT)."}]}],
        "planner-1.json": PLAN,
        "preflight-1.json": error,
        "transcript-planner-1-preflight.json": [call()],
        "planner-1-preflight.json": OTHER,
        "preflight-1-2.json": {"first_error": None, "flags": []},
        "transcript-planner-2.json": [call()],
        "planner-2.json": PLAN,
        "preflight-2.json": {"first_error": None, "flags": []},
    }, [{"kind": "attempt", "name": "attempt 1", "t": 40.0, "plan_id": "p2"},
        {"kind": "attempt_result", "name": "attempt 1", "t": 50.0, "status": "FAIL",
         "failed": ["strict.row.10"]},
        {"kind": "attempt", "name": "attempt 2", "t": 60.0, "plan_id": "p1"},
        {"kind": "attempt_result", "name": "attempt 2", "t": 70.0, "status": "PASS",
         "failed": []}],
        {"verdict": "PASS", "scenario": "rename-note", "topology": "solo",
         "model": "qwen3.8-27b", "elapsed_s": 70.0,
         "attempts": [result(1, False, ["strict.row.10"]), result(2, True)],
         "agent_totals": {"total_tokens": 600, "model_calls": 4}})
