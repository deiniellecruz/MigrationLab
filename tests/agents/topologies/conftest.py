"""Fixtures shared by the topology tests."""

import json

import pytest

from migproto import runner_api
from migproto.agents import loop
from migproto.agents.prompts import roles
from migproto.core.runlog import RunLog
from migproto.runner import staged

from agent_fakes import fake_runner
from swarm_fakes import REQUEST, report


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(roles, "gather_hits", lambda *a, **k: [])
    monkeypatch.setattr(loop, "SWARM_SIZE", 4)

    def go(llm, failures, dry=lambda p: report()):
        runs, fake = fake_runner(failures)
        executed = []
        monkeypatch.setattr(staged, "run", lambda log, p, tests, **k: executed.append(
            (p["stages"][0]["sql"][0], tests)) or fake(log, p, tests, **k))
        dried = []
        monkeypatch.setattr(runner_api, "dry_run",
                            lambda sid, p: dried.append(p["stages"][0]["sql"][0]) or dry(p))
        log = RunLog("test", root=tmp_path)
        result = loop.run_review(log, "llm", llm=llm, request=REQUEST)
        events = [json.loads(line) for line in (log.dir / "events.jsonl").open()]
        return result, executed, dried, events
    return go
