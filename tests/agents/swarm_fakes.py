"""A `swarm` stand-in model, plans and dry-run reports for the topology tests."""

import copy
import threading

from migproto.agents.client.budget import ReviewBudget

REQUEST = {"change": {"description": "rename note"}, "agent_topology": "swarm"}


def swarm_plan(sql="ALTER TABLE account_user ADD COLUMN customer_note text", **top):
    return {"plan_id": "p", "stages": [
        {"id": "e", "kind": "sql", "phase": "expand", "sql": [sql]},
        {"id": "d", "kind": "deploy_new"}, {"id": "r", "kind": "retire_old"}], **top}


def report(error=None, synced=False):
    after = {"note": "x", "customer_note": "x" if synced else None}
    return {"stages": [], "first_error": error and {"stage": "e", "error": error}, "probes": [
        {"point": "before d", "writes": [{"write": "UPDATE ...", "after": after,
                                          "before": {"note": "a", "customer_note": None}}]}]}


class SwarmLLM:
    model, base_url, temperature, top_p = "m", "http://test/v1", 1.0, 0.95
    reasoning_enabled = force_nonempty_content = True

    def __init__(self, sql_for, choice=1, **budget):
        self.sql_for, self.choice = sql_for, choice
        self.budget = ReviewBudget(**{"max_revisions": 2, "max_model_calls": 60,
                                      "max_total_tokens": 10**6, **budget})
        self.prompts, self.lock = {}, threading.Lock()

    def __copy__(self):    # planner clones share prompts, budget and lock, like the real client
        new = object.__new__(SwarmLLM)
        new.__dict__.update(self.__dict__)
        return new

    def serving_metadata(self):
        return {}

    def chat_json(self, system, user, transcript, validator=None, response_schema=None,
                  history=None):
        name = self.trace_name
        self.budget.begin_call()
        self.budget.finish_call({"total_tokens": 10}, 0.0, valid=True)
        with self.lock:
            self.prompts[name] = user
        if name.startswith("planner"):
            _, rnd, n = name.split("-")[:3]
            return validator(copy.deepcopy(swarm_plan(self.sql_for(int(rnd), int(n)))))
        if name.startswith("selector"):
            return validator({"reason": "r", "choice": self.choice})
        return {"findings": []}


def add(col):
    return f"ALTER TABLE account_user ADD COLUMN {col} text"
