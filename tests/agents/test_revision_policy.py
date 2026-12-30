"""Configuration I: revise from the best attempt, majority-reject stop, budget-sized rounds."""

from agent_fakes import FakeLLM
from agent_fakes import fake_runner as _runner

from migproto.agents import loop
from migproto.agents.client.budget import ReviewBudget
from migproto.agents.prompts import roles
from migproto.core.runlog import RunLog
from migproto.runner import staged


def test_single_revises_from_its_best_attempt_not_the_latest(monkeypatch, tmp_path):
    monkeypatch.setattr(roles, "gather_hits", lambda *a, **k: [])
    runs, fake = _runner([1, 15, 0])
    monkeypatch.setattr(staged, "run", fake)
    llm = FakeLLM(ReviewBudget(max_revisions=3, max_model_calls=40, max_total_tokens=10**6))
    log = RunLog("test", root=tmp_path)
    result = loop.run_review(log, "llm", llm=llm,
                             request={"change": {"description": "rename note"},
                                      "agent_topology": "single"})
    assert result["verdict"] == "PASS"
    revisions = [u for _, u in llm.prompts][1:]
    # Revision 1 follows attempt 1 (the only one); revision 2 goes back to attempt 1 (1 failed
    # check), not attempt 2 (15), and says why.
    assert '"attempt": 1' in revisions[0] and "is your attempt" not in revisions[0]
    assert "'Previous plan' is your attempt 1" in revisions[1]
    assert '"plan_id": "a1-p"' in revisions[1].split("Execution feedback")[0]
    assert loop.REVISION_RULE[:40] in revisions[1]
    events = (log.dir / "events.jsonl").read_text()
    assert '"kind": "revision_base"' in events and '"base_attempt": 1' in events


def test_progress_never_ranks_an_early_halt_above_a_plan_that_got_further():
    early = {"stages_run": ["e"], "failed_checks": ["stage.b.executes"]}
    further = {"stages_run": ["e", "d"], "failed_checks": [f"c{i}" for i in range(18)]}
    assert loop._progress(further) > loop._progress(early)


def test_parallel_stops_when_most_planners_and_the_runner_reject(monkeypatch, tmp_path):
    monkeypatch.setattr(roles, "gather_hits", lambda *a, **k: [])
    runs, fake = _runner([1] * 30, recommendation="reject")
    monkeypatch.setattr(staged, "run", fake)
    llm = FakeLLM(ReviewBudget(max_revisions=5, max_model_calls=40, max_total_tokens=10**6),
                  recommendation="reject")
    result = loop.run_review(RunLog("test", root=tmp_path), "llm", llm=llm,
                             scenario="unique-last-name",
                             request={"change": {"description": "unique last name"},
                                      "agent_topology": "parallel",
                                      "scenario": "unique-last-name"})
    assert result["verdict"] == "FAIL" and len(runs) == 3      # one round, then stop
    assert result["runner_recommendation"] == "reject"


def test_round_narrows_to_the_furthest_lineages_when_budget_is_short(tmp_path):
    log = RunLog("test", root=tmp_path)

    def lineage(failed):
        return {"history": [{"record": {"stages_run": ["e", "d"],
                                        "failed_checks": ["x"] * failed}}]}
    lineages = [lineage(9), lineage(1), lineage(4)]
    budget = ReviewBudget(max_model_calls=40, max_total_tokens=100)
    budget.model_calls, budget.total_tokens = 7, 70        # 10 per call, 30 left = 1 lineage
    assert loop._affordable(lineages, budget, log, "agent:x", 2) == [1]
    budget.total_tokens = 30                               # 70 left = 3 lineages
    assert loop._affordable(lineages, budget, log, "agent:x", 2) == [0, 1, 2]
    budget.total_tokens, budget.model_calls = 30, 36       # 4 calls left = 2 lineages
    assert loop._affordable(lineages, budget, log, "agent:x", 2) == [1, 2]
