"""Shared move-columns plan helpers for runner and dry-run tests."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOOD = json.loads((ROOT / "research/scenarios/proposals/strict/move-columns/batched-trigger.json").read_text())
SQL = {s["id"]: s["sql"] for s in GOOD["stages"] if s["kind"] == "sql"}


def changed(repeat=False, **stage_sql):
    plan = json.loads(json.dumps(GOOD))
    for st in plan["stages"]:
        if st["id"] in stage_sql:
            st["sql"] = stage_sql[st["id"]]
            if not repeat:
                st.pop("repeat_until_zero_rows", None)
    return plan
