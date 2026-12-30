
import pytest
import requests
from agent_fakes import Response

from migproto.agents.client.budget import (
    BudgetExceeded,
    PreDispatchBudgetRefusal,
    ReviewBudget,
)
from migproto.agents.client.llm import LLM, LLMError


def test_recount_retry_and_cap_output_to_remaining_tokens(monkeypatch):
    monkeypatch.setenv("MIGPROTO_LLM_MAX_COMPLETION_TOKENS", "15")
    calls = []
    counts = iter([10, 25])
    replies = iter([Response("bad", usage={"total_tokens": 13}),
                    Response("{}", usage={"prompt_tokens": 25, "completion_tokens": 2})])

    def post(url, **kwargs):
        calls.append((url, kwargs["json"]))
        if url.endswith("/tokenize"):
            response = Response()
            response._body = {"count": next(counts)}
            return response
        return next(replies)

    monkeypatch.setattr(requests, "post", post)
    budget = ReviewBudget(max_total_tokens=40)
    llm = LLM("http://localhost:8000/v1", model="test", budget=budget)
    assert llm.serving_metadata()["max_completion_tokens"] == 15
    assert llm.chat_json("system", "user") == {}
    assert budget.total_tokens == 40 and budget.reserved_tokens == 0
    with pytest.raises(PreDispatchBudgetRefusal, match="token budget") as refusal:
        llm.chat_json("system", "more")
    assert refusal.value.limit == "tokens"
    assert len(calls) == 4 and budget.model_calls == 2
    for i, cap in [(0, 15), (2, 2)]:
        url, query = calls[i]
        _, payload = calls[i + 1]
        assert url == "http://localhost:8000/tokenize"
        assert query["add_generation_prompt"] is True
        for key in ("model", "messages", "chat_template_kwargs"):
            assert query[key] == payload[key]
        assert len(query["messages"]) == i + 2
        assert payload["max_completion_tokens"] == cap


@pytest.mark.parametrize("status,count,error", [
    (404, None, LLMError), (200, -1, LLMError), (200, 40, PreDispatchBudgetRefusal),
])
def test_no_generation_without_a_prompt_that_fits(monkeypatch, status, count, error):
    monkeypatch.setenv("MIGPROTO_LLM_MAX_COMPLETION_TOKENS", "10")

    def post(url, **kwargs):
        assert url.endswith("/tokenize")
        response = Response(status=status)
        response._body = {"count": count}
        return response

    monkeypatch.setattr(requests, "post", post)
    budget = ReviewBudget(max_total_tokens=40)
    with pytest.raises(error) as refusal:
        LLM(model="test", budget=budget).chat_json("system", "user")
    if error is PreDispatchBudgetRefusal:
        assert refusal.value.limit == "tokens"
    assert budget.model_calls == budget.reserved_tokens == 0


@pytest.mark.parametrize("transport", ["timeout", "http_error"])
def test_failed_generation_keeps_its_allowance(monkeypatch, transport):
    monkeypatch.setenv("MIGPROTO_LLM_MAX_COMPLETION_TOKENS", "10")

    def post(url, **kwargs):
        if url.endswith("/tokenize"):
            response = Response()
            response._body = {"count": 5}
            return response
        if transport == "timeout":
            raise requests.Timeout("late")
        return Response(status=503)

    monkeypatch.setattr(requests, "post", post)
    budget = ReviewBudget(max_total_tokens=15)
    with pytest.raises(BudgetExceeded, match="token budget") as exhausted:
        LLM(model="test", budget=budget).chat_json("system", "user")
    assert type(exhausted.value) is BudgetExceeded
    assert budget.unmetered_calls == budget.model_calls == 1
    assert budget.total_tokens == budget.reserved_tokens == 0
    assert budget.unmetered_reserved_tokens == 15
    assert budget.snapshot()["remaining"]["tokens"] == 0


def test_live_model_must_be_explicit(monkeypatch):
    monkeypatch.delenv("MIGPROTO_LLM_MODEL", raising=False)
    with pytest.raises(LLMError, match="required"):
        LLM()


def test_structured_output_is_validated_and_retried(monkeypatch):
    responses = iter([
        Response('{"wrong": true}', usage={"total_tokens": 2}),
        Response('{"ok": true}', usage={"prompt_tokens": 2, "completion_tokens": 1}),
    ])
    payloads = []

    def post(*args, **kwargs):
        payloads.append(kwargs["json"])
        return next(responses)

    monkeypatch.setattr(requests, "post", post)
    budget = ReviewBudget(max_model_calls=3, max_total_tokens=20)
    llm = LLM(model="nemotron-test", budget=budget)

    def validate(obj):
        if obj != {"ok": True}:
            raise ValueError("missing ok")
        return obj

    transcript = []
    result = llm.chat_json("system", "user", transcript, validator=validate,
                           response_schema={"name": "x", "schema": {"type": "object"}})
    assert result == {"ok": True}
    assert budget.model_calls == 2
    assert budget.total_tokens == 5
    assert [entry["schema_valid"] for entry in transcript] == [False, True]
    assert payloads[0]["temperature"] == 1.0
    assert payloads[0]["top_p"] == 0.95
    assert payloads[0]["response_format"]["type"] == "json_schema"


@pytest.mark.parametrize("compact", [False, True])
def test_retry_context_preserves_transcript_and_completed_history(monkeypatch, compact):
    monkeypatch.setenv("MIGPROTO_LLM_COMPACT_RETRIES", str(compact))
    partial = Response("partial" * 1000, usage={"total_tokens": 10})
    partial.json()["choices"][0]["finish_reason"] = "length"
    replies = iter([partial, Response("invalid", usage={"total_tokens": 7}),
                    Response("{}", usage={"total_tokens": 5})])
    monkeypatch.setattr(requests, "post", lambda *a, **k: next(replies))
    llm = LLM(model="test")
    transcript, history = [], []
    assert llm.chat_json("system", "original", transcript, history=history) == {}
    assert llm.serving_metadata()["compact_retries"] is compact
    assert llm.budget.total_tokens == 22
    assert [m["content"] for m in history] == ["system", "original", "{}"]
    assert transcript[0]["response"] == partial.text
    assert transcript[0]["messages"] == history[:2]
    retry, final = [record["messages"] for record in transcript[1:]]
    assert final[-2]["content"] == "invalid" and "invalid" in final[-1]["content"]
    if compact:
        assert len(retry) == 2 and retry[-1]["content"].startswith("original\n\n")
        assert "output limit" in retry[-1]["content"]
        assert final[:-2] == history[:2]
    else:
        assert retry[-2]["content"] == partial.text and final[:-2] == retry


def test_reasoning_without_content_is_not_accepted(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: Response(
        "", usage={"total_tokens": 1}, reasoning="private reasoning"
    ))
    llm = LLM(model="nemotron-test", budget=ReviewBudget(max_model_calls=3))
    transcript = []
    with pytest.raises(LLMError, match="empty message.content"):
        llm.chat_json("system", "user", transcript)
    assert len(transcript) == 3
    assert all(not entry["schema_valid"] for entry in transcript)


def test_request_failure_is_recorded(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.Timeout("late")

    monkeypatch.setattr(requests, "post", fail)
    llm = LLM(model="nemotron-test", budget=ReviewBudget(max_model_calls=3))
    transcript = []
    with pytest.raises(LLMError, match="request failed"):
        llm.chat_json("system", "user", transcript)
    assert len(transcript) == 3
    assert all(entry["usage"] is None for entry in transcript)


def test_request_failure_retries_the_same_messages(monkeypatch):
    calls = []

    def post(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise requests.Timeout("late")
        return Response('{"ok": true}', usage={"total_tokens": 1})

    monkeypatch.setattr(requests, "post", post)
    llm = LLM(model="nemotron-test", budget=ReviewBudget(max_model_calls=3))
    assert llm.chat_json("system", "user", []) == {"ok": True}
    assert calls[1]["json"]["messages"] == calls[0]["json"]["messages"]


def test_request_timeout_is_capped_by_remaining_wall_budget(monkeypatch):
    timeouts = []

    def post(*args, **kwargs):
        timeouts.append(kwargs["timeout"])
        return Response('{"ok": true}', usage={"total_tokens": 1})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setenv("MIGPROTO_LLM_TIMEOUT", "120")
    llm = LLM(model="nemotron-test", budget=ReviewBudget(max_wall_seconds=30))
    llm.chat_json("system", "user", [])
    assert llm.timeout == 120
    assert 1.0 <= timeouts[0] <= 30


def test_ollama_reasoning_field_is_recorded(monkeypatch):
    response = Response('{"ok": true}', usage={"total_tokens": 1})
    message = response._body["choices"][0]["message"]
    del message["reasoning_content"]
    message["reasoning"] = "thinking"
    monkeypatch.setattr(requests, "post", lambda *a, **k: response)
    llm = LLM(model="nemotron-test", budget=ReviewBudget())
    transcript = []
    llm.chat_json("system", "user", transcript)
    assert transcript[0]["reasoning_content"] == "thinking"


def test_thinking_budget_is_sent_and_recorded(monkeypatch):
    payloads = []

    def post(*args, **kwargs):
        payloads.append(kwargs["json"])
        return Response('{"ok": true}', usage={"total_tokens": 1})

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setenv("MIGPROTO_LLM_THINKING_BUDGET", "4096")
    llm = LLM(model="nemotron-test", budget=ReviewBudget())
    llm.chat_json("system", "user", [])
    assert payloads[0]["thinking_token_budget"] == 4096
    assert llm.serving_metadata()["thinking_token_budget"] == 4096

    monkeypatch.delenv("MIGPROTO_LLM_THINKING_BUDGET")
    payloads.clear()
    llm = LLM(model="nemotron-test", budget=ReviewBudget())
    llm.chat_json("system", "user", [])
    assert "thinking_token_budget" not in payloads[0]
    assert llm.serving_metadata()["thinking_token_budget"] is None


def test_advisory_precheck_retries_then_lets_the_last_reply_through(monkeypatch):
    from migproto.agents.prompts.facts import PreCheckError
    from migproto.definitions import plans

    def run(replies, retries=2):
        it = iter(Response(r) for r in replies)
        monkeypatch.setattr(requests, "post", lambda *a, **k: next(it))
        llm = LLM(model="nemotron-test", budget=ReviewBudget(max_model_calls=5))

        def validate(obj):
            if obj.get("hard"):
                raise plans.PlanError("hard error")
            if obj.get("pre"):
                raise PreCheckError("advisory miss")
            return obj

        transcript = []
        return llm.chat_json("s", "u", transcript, retries=retries, validator=validate), \
            transcript

    # Corrected within the retries: the advisory error was sent back like any other.
    obj, t = run(['{"pre": 1}', '{"ok": 1}'])
    assert obj == {"ok": 1} and [e["schema_valid"] for e in t] == [False, True]
    # Still not met on the final retry: the plan goes through, and the miss is recorded.
    obj, t = run(['{"pre": 1}', '{"pre": 2}', '{"pre": 3}'])
    assert obj == {"pre": 3} and t[-1]["schema_valid"] and "advisory" in t[-1]["error"]
    # A hard error on the final retry still fails the call.
    with pytest.raises(LLMError, match="hard error"):
        run(['{"pre": 1}', '{"pre": 2}', '{"hard": 1}'])


def test_plan_validator_runs_hard_checks_before_prechecks():
    from migproto.agents.prompts import facts
    from migproto.definitions import plans
    sc = facts.for_scenario(None, [])
    validate = facts.plan_validator(sc)
    plan = {"plan_id": "p", "stages": [
        {"id": "e", "kind": "sql", "phase": "expand",
         "sql": ["UPDATE account_user SET customer_note = note LIMIT 5"]},
        {"id": "d", "kind": "deploy_new", "migration": "state_only", "variant": "nope"},
        {"id": "r", "kind": "retire_old"},
        {"id": "c", "kind": "sql", "phase": "contract", "sql": ["COMMENT ON TABLE account_user IS 'fixture'"]}]}
    with pytest.raises(plans.PlanError) as err:
        validate(plan)
    assert not isinstance(err.value, facts.PreCheckError)       # the variant error wins
    del plan["stages"][1]["variant"]
    with pytest.raises(facts.PreCheckError, match="syntax"):
        validate(plan)
