"""Runner stand-in for Gym tests."""

from migproto.core.runlog import RunLog
from migproto.runner import staged


class FakeRunner:
    """Stands in for staged.run: records one check per entry of `checks` and returns the
    runner's result shape, with the runner's own recommendation rule."""

    def __init__(self, checks=None, raises=None):
        self.checks = checks or {"case.old_write_new_read": True}
        self.raises = raises
        self.calls = []

    def __call__(self, log: RunLog, plan, tests, provenance="scripted", keep_db=False,
                 scenario=None):
        self.calls.append({"plan": plan, "tests": tests, "provenance": provenance,
                           "scenario": scenario})
        if self.raises:
            raise self.raises
        for name, ok in self.checks.items():
            log.check(name, ok, provenance="runner")
        failed = [c for c in log.checks if c["status"] == "FAIL"]
        ok = not failed
        return {"ok": ok, "plan_id": plan["plan_id"], "completed_all_stages": True,
                "halted": None if ok else "checks failed", "stages": [],
                "failed_checks": [staged.feedback_view(c) for c in failed],
                "run_db": None, "scenario": scenario,
                "recommendation": staged.recommendation(ok, plan)}
