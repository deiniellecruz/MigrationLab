"""Stand-ins shared by the agent tests: a rename plan, a model, a runner and an HTTP reply."""

import threading

import requests


def rename_plan(plan_id="p", recommendation=None):
    out = {"plan_id": plan_id, "stages": [
        {"id": "e", "kind": "sql", "phase": "expand",
         "sql": ["ALTER TABLE account_user ADD COLUMN customer_note text"]},
        {"id": "d", "kind": "deploy_new"}, {"id": "r", "kind": "retire_old"}]}
    if recommendation:
        out["recommendation"] = recommendation
    return out


class FakeLLM:
    model = "nemotron-test"
    base_url = "http://test/v1"
    temperature = 1.0
    top_p = 0.95
    reasoning_enabled = True
    force_nonempty_content = True

    def __init__(self, budget, recommendation=None, tokens=10):
        self.budget = budget
        self.recommendation = recommendation
        self.tokens = tokens
        self.prompts = []
        self.lock = threading.Lock()

    def serving_metadata(self):
        return {}

    def chat_json(self, system, user, transcript, validator=None, response_schema=None,
                  history=None):
        self.budget.begin_call()
        self.budget.finish_call({"total_tokens": self.tokens}, 0.0, valid=True)
        if response_schema and response_schema["name"] == "migration_plan":
            with self.lock:
                self.prompts.append((getattr(self, "trace_name", ""), user))
            return validator(rename_plan(recommendation=self.recommendation))
        if response_schema:
            return {"checks": [], "custom_cases": []}
        return {"findings": [], "implicit_paths": [], "summary": "s"}


def fake_runner(failures_per_attempt, recommendation=None):
    runs = []

    def fake(log, plan, tests, provenance, keep_db=False, scenario=None):
        n = failures_per_attempt[len(runs)]
        runs.append(plan["plan_id"])
        for j in range(n):
            log.check(f"case.{j}", False, provenance="runner")
        if not n:
            log.check("case.ok", True, provenance="runner")
        out = {"ok": n == 0, "plan_id": plan["plan_id"], "halted": None,
               "stages": [{"stage": "e"}, {"stage": "d"}],
               "failed_checks": [{"name": f"case.{j}"} for j in range(n)]}
        if recommendation:
            out["recommendation"] = recommendation
        return out
    return runs, fake


class Response:
    def __init__(self, content="{}", status=200, usage=None, reasoning=None):
        self.status_code = status
        self.text = content
        self._body = {
            "choices": [{"message": {
                "content": content,
                "reasoning_content": reasoning,
            }}],
            "usage": usage,
        }

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))
