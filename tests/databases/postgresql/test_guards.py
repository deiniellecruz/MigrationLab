import json

import pytest

from migproto.core.config import PROPOSALS
from migproto.databases.postgresql import db


def load(name):
    return json.loads((PROPOSALS / "scripted" / name).read_text())


@pytest.mark.parametrize(
    ("_case", "host", "dbname"),
    [
        ("remote_host", "10.0.0.5", "migproto_run_x"),
        ("seed_db", "127.0.0.1", "migproto_seed"),
        ("postgres_db", "localhost", "postgres"),
    ],
)
def test_guard_target_rejects(_case, host, dbname):
    with pytest.raises(db.GuardError):
        db.guard_target(host, dbname)


def test_guard_target_accepts_disposable():
    db.guard_target("127.0.0.1", "migproto_run_abc")


@pytest.mark.parametrize(
    "statement",
    [
        "DROP DATABASE saleor",
        "drop table account_user",
        "TRUNCATE account_user",
        "COPY account_user TO PROGRAM 'sh'",
        "CREATE EXTENSION dblink",
        "ALTER SYSTEM SET fsync = off",
        "CREATE ROLE x",
        "GRANT ALL ON account_user TO public",
        "SELECT pg_read_file('/etc/passwd')",
        "CREATE FUNCTION f() RETURNS int LANGUAGE plpython3u AS $$ return 1 $$",
    ],
)
def test_guard_sql_denylist(statement):
    with pytest.raises(db.GuardError):
        db.guard_sql(statement)


def test_guard_sql_allows_plan_statements():
    for name in ("plan_v1.json", "plan_v2.json"):
        for stage in load(name)["stages"]:
            for statement in stage.get("sql", []):
                db.guard_sql(statement)
