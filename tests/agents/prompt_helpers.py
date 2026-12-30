"""Capture rendered prompts and collect the answers that must never appear in them."""

import json

from migproto.agents.client.budget import ReviewBudget
from migproto.core.config import PROPOSALS

FAKE_SQL = "COMMENT ON TABLE account_user IS 'fake_planner_statement 424242'"


def scripted_answers() -> set[str]:
    out = set()
    for path in (PROPOSALS / "scripted").rglob("*.json"):
        obj = json.loads(path.read_text())
        for st in obj.get("stages", []) if isinstance(obj, dict) else []:
            out.update(st.get("sql", []))
            if len(st.get("description", "")) > 30:
                out.add(st["description"])
        for key in ("summary", "write_consistency", "revision_notes", "rationale"):
            if isinstance(obj, dict) and len(str(obj.get(key) or "")) > 30:
                out.add(obj[key])
        for case in obj.get("custom_cases", []) if isinstance(obj, dict) else []:
            out.add(case["id"])
            out.update(s["value"] for s in case["steps"] if s.get("value"))
        for finding in obj.get("findings", []) if isinstance(obj, dict) else []:
            if len(finding.get("reason", "")) > 30:
                out.add(finding["reason"])
    return out


def verdict_labels() -> set[str]:
    out = set()
    for path in (PROPOSALS / "manual" / "scenarios").glob("*.json"):
        label = json.loads(path.read_text())
        out.add(label["note"])
        for name, expected in label["plans"].items():
            out.add(expected["why"])
            out.add(f'"verdict": "{expected["verdict"]}"')
            out.add(f"{label['scenario']}/{name}")
    return out


FORBIDDEN_PATHS = ["proposals/scripted", "proposals/manual", "patches/", "examples/",
                   "heldout/", "ground_truth"]


class CapturingLLM:
    model = "capture"
    base_url = "http://capture/v1"
    temperature = 1.0
    top_p = 1.0
    reasoning_enabled = False
    force_nonempty_content = False

    def __init__(self, variant: str):
        self.budget = ReviewBudget()
        self.calls: list[str] = []
        self.migration = "state_only" if variant == "state_only" else "apply"

    def serving_metadata(self):
        return {}

    def chat_json(self, system, user, transcript, validator=None, response_schema=None,
                  history=None):
        self.calls += [system, user]
        if response_schema and response_schema["name"] == "migration_plan":
            obj = {"plan_id": "p", "recommendation": "staged_rollout", "stages": [
                {"id": "e", "kind": "sql", "phase": "expand", "sql": [FAKE_SQL]},
                {"id": "d", "kind": "deploy_new", "migration": self.migration},
                {"id": "r", "kind": "retire_old"},
                {"id": "c", "kind": "sql", "phase": "contract", "sql": [FAKE_SQL]}]}
            return validator(obj) if validator else obj
        if response_schema and response_schema["name"] == "tester_proposal":
            return {"checks": [], "custom_cases": []}
        if "Summarize" in user:
            return {"summary": "fake summary", "suspected_cause": "fake cause"}
        return {"findings": [], "implicit_paths": []}
