"""A plan with one invalid statement, its fix, and mocked chat replies for SQL retry tests."""

import json

from agent_fakes import Response, rename_plan

BROKEN = "CREATE TEMP TRIGGER test BEFORE UPDATE ON account_user EXECUTE FUNCTION target()"
FIXED = BROKEN.replace("TEMP ", "")


def broken_plan():
    plan = rename_plan("opening")
    plan["stages"][0]["sql"].append(BROKEN)
    return plan


def http_reply(value, finish="stop"):
    r = Response(value if isinstance(value, str) else json.dumps(value), usage={"total_tokens": 10})
    r._body["choices"][0]["finish_reason"] = finish
    return r


def schema_names(sent):
    return [p["response_format"].get("json_schema", {}).get("name") for p in sent]
