"""Small plan builders for dry-run tests."""


def plan(*sql, later=()):
    return {"plan_id": "p", "stages": [
        {"id": "expand", "kind": "sql", "phase": "expand", "sql": list(sql)},
        {"id": "deploy", "kind": "deploy_new", "migration": "state_only"},
        {"id": "retire", "kind": "retire_old"},
        {"id": "drop", "kind": "sql", "phase": "contract", "sql": list(later) or ["UPDATE account_user SET note = note"]}]}
