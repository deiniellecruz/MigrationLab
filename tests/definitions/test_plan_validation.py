import copy
import json

import pytest

from migproto.core.config import PROPOSALS
from migproto.definitions import plans


def load(name):
    return json.loads((PROPOSALS / "scripted" / name).read_text())


def test_scripted_plans_valid():
    plans.validate_plan(load("plan_v1.json"))
    plans.validate_plan(load("plan_v2.json"))
    plans.validate_tests(load("tester.json"))


def _mutate(fn):
    plan = copy.deepcopy(load("plan_v2.json"))
    fn(plan)
    return plan


@pytest.mark.parametrize(
    ("_case", "mutation"),
    [
        ("unknown_top_key", lambda p: p.update(execute_python="import os")),
        ("unknown_stage_key", lambda p: p["stages"][0].update(shell="rm -rf /")),
        ("bad_kind", lambda p: p["stages"][2].update(kind="run_script")),
        ("missing_retire", lambda p: p["stages"].pop(3)),
        ("duplicate_deploy", lambda p: p["stages"].insert(0, dict(p["stages"][2]) | {"id": "d2"})),
        ("no_sql_stage", lambda p: p.update(stages=[s for s in p["stages"] if s["kind"] != "sql"])),
        ("no_effect_stage", lambda p: p["stages"][4].update(sql=["SELECT count(*) FROM account_user"])),
        ("denylisted_sql", lambda p: p["stages"][4]["sql"].append("DROP TABLE account_user")),
        ("sql_on_app_stage", lambda p: p["stages"][2].update(sql=["SELECT 1"])),
        ("empty_sql", lambda p: p["stages"][0].update(sql=[])),
    ],
)
def test_plan_schema_rejects(_case, mutation):
    with pytest.raises(plans.PlanError):
        plans.validate_plan(_mutate(mutation))


def test_tests_schema_rejects_bad_step():
    with pytest.raises(plans.PlanError):
        plans.validate_tests({"custom_cases": [{"id": "x", "steps": [{"app": "both", "op": "read",
                                                                       "user": "A"}]}]})
