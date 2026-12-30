"""The `review` fixture for strict-check reviews: a capturing model and a failing fake runner."""

import pytest

from migproto.runner import staged
from migproto.agents import loop
from migproto.agents.prompts import roles
from migproto.core.runlog import RunLog

from prompt_helpers import CapturingLLM


@pytest.fixture
def review(monkeypatch, tmp_path):
    monkeypatch.setattr(roles, "gather_hits", lambda *a, **k: [
        {"ref": "saleor/account/models.py:1", "line": "x", "context": "x = 1"}])
    monkeypatch.setattr(loop.runner_api, "dry_run", lambda *a: {"probes": [], "stages": [], "first_error": None})
    seen = []

    def fake_run(log, plan, tests, provenance, keep_db=False, scenario=None, **strict_args):
        seen.append(strict_args)
        log.check("strict.row.10", False, expected={"note": "SECRET-G"},
                  observed={"note": "SECRET-A"})
        log.check("strict.longest_wait", False, expected={"seconds_at_most": 1.0},
                  observed={"seconds": 5.4, "by": "UPDATE everything"})
        return {"ok": False, "plan_id": plan["plan_id"], "halted": None, "stages": [],
                "failed_checks": [], "recommendation": "reject"}
    monkeypatch.setattr(staged, "run", fake_run)

    def go(topology="solo", scenario="rename-note"):
        llm = CapturingLLM("state_only")
        log = RunLog("t", root=tmp_path)
        result = loop.run_review(log, "llm", llm=llm, topology=topology, scenario=scenario)
        return result, "\n".join(map(str, llm.calls)), seen, log
    return go
