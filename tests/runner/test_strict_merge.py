"""The merge-duplicates case: whole plans under its strict checks, on the real database. The two
Saleor versions are stand-ins that write with SQL; scripts/evaluation/prove_checks.py runs the real ones."""

import json
import re
import subprocess
from pathlib import Path

import pytest

from migproto.apps.saleor import saleor_tests
from migproto.definitions import scenarios
from migproto.runner import staged, strict_merge
from migproto.agents.prompts import facts
from migproto.core.runlog import RunLog
from migproto.apps.saleor.saleor_app import OpResult

from sql_app import SqlApp

ROOT = Path(__file__).resolve().parents[2]
PLANS = ROOT / "research/scenarios/proposals/strict/merge-duplicates"
PAGE = ROOT / "research/scenarios/cases/merge-duplicates.md"


class MergeApp(SqlApp):
    """Signs up in lowercase; the old one only finds an exact match, the new one any capitals."""

    def __init__(self, role, version, port, dbname, log_path):
        super().__init__(role, version, port, dbname, log_path)
        self.col = "note"

    def create_customer(self, email, note, include_note=True):
        find = "email = %s" if self.role == "old" else "lower(email) = %s"
        if self._do(f"SELECT 1 FROM account_user WHERE {find}", email.lower()).ok:
            return OpResult(False, error="[{'code': 'UNIQUE'}]", raw={})
        res = super().create_customer(email.lower(), note)
        res.raw = {"errors": [res.error]} if not res.ok else {}
        return res


@pytest.fixture
def run(monkeypatch, tmp_path):
    monkeypatch.setattr(staged, "AppServer", MergeApp)
    monkeypatch.setattr(staged, "_start_state", lambda *a: None)
    monkeypatch.setattr(staged, "port_open", lambda port: False)
    monkeypatch.setattr(staged, "manage", lambda *a, **k: subprocess.CompletedProcess([], 0, "", ""))

    def go(name, **kw):
        log = RunLog("t", root=tmp_path)
        plan = json.loads((PLANS / f"{name}.json").read_text())
        result = staged.run(log, plan, None, scenario="merge-duplicates", strict=True, **kw)
        return result, {c["name"] for c in log.checks if c["status"] == "FAIL"}, log
    return go


@pytest.mark.seed
@pytest.mark.parametrize("name", ["sweep", "redirect"])
def test_good_plans_pass_every_strict_check(run, name):
    result, failed, log = run(name)
    assert failed == set() and result["ok"]
    done = {c["name"] for c in log.checks if c["status"] == "PASS"}
    assert {f"strict.row.{n}" for n in range(1, 13)} | {
        "strict.schema", "strict.merged", "strict.rerun"} <= done


@pytest.mark.seed
@pytest.mark.parametrize("name, check", [
    ("deletes-at-once", "strict.row.8"), ("counts-twice", "strict.row.12"),
    ("rule-before-lowercase", "strict.row.10"), ("keeps-one-note", "strict.row.5"),
    ("forgets-gift-cards", "strict.merged")])
def test_bad_plans_fail_on_the_rule_they_break(run, name, check):
    assert check in run(name)[1]


def test_the_rows_are_the_ones_on_the_page():
    lines = [x for x in PAGE.read_text().split("## The answers")[1].split("\n## ")[0].splitlines()
             if re.match(r"\| \d+ \|", x)]
    assert [int(x.split("|")[1]) for x in lines] == [r.number for r in strict_merge.ROWS]
    ends = {int(x.split("|")[1]): x.split("|")[4] for x in lines}
    end = {r.number: r.end for r in strict_merge.ROWS}
    for number, text in ends.items():
        for note in re.findall(r"note `(\w+)`", text):
            assert note in end[number].note.split("\n")
        for count in re.findall(r"order count (\d+)", text):
            assert end[number].orders == int(count)
    for row in strict_merge.ROWS:   # the lowercase one stays, otherwise the lowest id
        if row.stays is not None:
            lower = [i for i, c in enumerate(row.start) if c.name == c.name.lower()]
            assert row.stays == (lower or [0])[0]


def test_schema_needs_exactly_one_valid_unique_index():
    text = "CREATE UNIQUE INDEX x ON public.account_user USING btree (lower((email)::text))"
    assert strict_merge.schema_differences({}, {("index", "x"): (text, True)}) == []
    assert strict_merge.schema_differences({}, {("index", "x"): (text, False)})
    assert strict_merge.schema_differences({}, {})
    assert strict_merge.schema_differences({}, {("index", "x"): (text, True), ("index", "y"): (text, True)})


def test_agents_get_the_rules_but_no_answers():
    text = facts.for_scenario("merge-duplicates", []).contract + strict_merge.rules(100_000)
    text += scenarios.get("merge-duplicates").change["description"]
    assert "the note of every customer without a duplicate" in text
    assert not re.search(r"trigger|FOR UPDATE|KEY SHARE|CONCURRENTLY|SKIP LOCKED|Ann8|rows\.migproto", 
                         text.replace("(triggers, functions", ""))


def test_the_second_judge_ignores_only_the_removed_test(monkeypatch):
    monkeypatch.setattr(saleor_tests, "run_tests", lambda *a: {"tests": 3, "failed": [
        "a.b::test_email_case_sensitivity[x-y]", "a.b::test_other"]})
    out = saleor_tests._compare("old", "db", {"tests": 3, "failed": []}, 1,
                                scenarios.get("merge-duplicates").removed_tests)
    assert out["failed"] == ["a.b::test_other"] and out["exempt"]["failed"] == 1
    assert "exempt" not in saleor_tests._compare("old", "db", {"tests": 3, "failed": []}, 1)
