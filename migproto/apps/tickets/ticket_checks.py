"""Mandatory checks and evidence scope for the bundled tickets application.

The runner (migproto/runner/staged.py) owns stage order, the retirement gate and the verdict. This module
refuses unsupported runs before a database exists, records what each stage left behind, and makes
a mandatory check that never ran an error. This project wrote both the application and these
checks; there is no second judge.
"""

import hashlib
import json
from dataclasses import dataclass, field

from ...databases.base import DatabaseAdapter, schema_changes
from ...databases.postgresql import db
from ...core.runlog import MANUAL, RunLog
from ...definitions import plans

APP_ID = "tickets"
SCENARIO_ID = "tickets-rename-memo"
TABLE = "tickets_ticket"
OLD, NEW = "memo", "internal_memo"
OLD_VERSION = "tickets-old"
MIGRATION = "0002_rename_memo"
MIGRATION_LEDGER = "public.django_migrations"   # Django writes here on every migrate
VERSIONS = {"state_only": "tickets-new", "apply": "tickets-immediate"}
# case -> (application that writes, operation); the other application must read the value back.
CASES = {"old_write_new_read": ("old", "write"), "new_write_old_read": ("new", "write"),
         "old_create_new_read": ("old", "create"), "new_create_old_read": ("new", "create")}
MANDATORY = (*(f"case.{c}" for c in CASES), f"preservation.{OLD}", f"preservation.{NEW}",
             "old_stopped", "new_after_retire", "final_columns")
# Scenario fields that ask for checks this module does not have. Ignoring one would be an empty pass.
UNSUPPORTED = ("not_null", "unchanged", "moved_to", "merges", "prepare_sql", "rename_hooks")


@dataclass
class Context:
    log: RunLog
    dbname: str
    servers: dict
    new_version: str
    sources: dict[str, str | None]
    first: int                       # index in log.checks where this run's ticket checks start
    seed_rows: int = 0
    expected: dict[int, str | None] = field(default_factory=dict)
    target: int | None = None        # row the write checks update; seeded rows stay untouched
    values_made: int = 0
    is_deployed: bool = False
    is_retired: bool = False

    def check(self, name: str, passed: bool, **data) -> bool:
        return self.log.check(name, passed, app_id=APP_ID, app_sources=self.sources, **data)


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise plans.PlanError(f"tickets: {message}")


def _tuple(sc, name: str) -> tuple:
    return tuple(getattr(sc, name, None) or ())


def validate(sc, plan: dict, tests: dict | None) -> None:
    """Refuse anything the ticket checks cannot judge. Never touches a database."""
    _require(getattr(sc, "id", None) == SCENARIO_ID and getattr(sc, "app_id", None) == APP_ID,
             f"only scenario {SCENARIO_ID} of application {APP_ID} is supported")
    _require(sorted(_tuple(sc, "cases")) == sorted(CASES), f"cases must be exactly {list(CASES)}")
    _require(_tuple(sc, "preserve") == (OLD, NEW), f"preserve must be {(OLD, NEW)}")
    _require(_tuple(sc, "present_after_contract") == (NEW,),
             f"present_after_contract must be {(NEW,)}")
    _require(_tuple(sc, "absent_after_contract") == (OLD,),
             f"absent_after_contract must be {(OLD,)}")
    _require((getattr(sc, "change", None) or {}).get("table") == TABLE, f"table must be {TABLE}")
    _require(getattr(sc, "old_version", None) == OLD_VERSION, f"old version must be {OLD_VERSION}")
    declared = {mode: (v.version, v.migration)
                for mode, v in (getattr(sc, "variants", None) or {}).items()}
    _require(declared == {mode: (v, MIGRATION) for mode, v in VERSIONS.items()},
             f"variants must be {VERSIONS} with migration {MIGRATION}")
    asked = [name for name in UNSUPPORTED if getattr(sc, name, None)]
    _require(not asked, f"unsupported scenario checks: {asked}")

    _require(tests is None or (isinstance(tests, dict) and tests.get("checks") == []
                               and set(tests) <= {"checks", "provenance"}
                               and tests.get("provenance", MANUAL) == MANUAL),
             'extra checks are not supported; use {"checks": []}')

    plans.validate_plan(plan)
    stages = plan["stages"]
    kinds = [st["kind"] for st in stages]
    _require("rollback_check" not in kinds, "rollback_check is not supported")
    deploy, retire = kinds.index("deploy_new"), kinds.index("retire_old")
    _require(deploy < retire, "deploy_new must come before retire_old")
    mode = plans.deploy_migration(plan)
    _require(plans.deploy_variant(plan) == mode, "variant must match the migration mode")
    if mode == "apply":
        _require(kinds == ["deploy_new", "retire_old"],
                 "an apply plan is deploy_new then retire_old, without sql stages")
        return
    phases = [st.get("phase") if st["kind"] == "sql" else None for st in stages]
    _require("contract" in phases, "a state_only plan needs a contract stage")
    _require("expand" in phases[:deploy], "an expand stage must come before deploy_new")
    _require("backfill" not in phases[:phases.index("expand")], "backfill cannot precede expand")
    # A contract before retire_old is allowed here: the runner's retirement gate must refuse it.
    _require(not {"expand", "backfill"} & set(phases[phases.index("contract"):]),
             "expand and backfill cannot follow contract")


def introspect(log: RunLog, dbname: str) -> dict:
    """Record the ticket table's schema as the scope of the observations that follow."""
    cols = db.query(dbname, "SELECT column_name, data_type, is_nullable, column_default "
                            "FROM information_schema.columns WHERE table_schema = 'public' "
                            "AND table_name = %s ORDER BY ordinal_position", (TABLE,))
    key = db.query(dbname, "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
                           "ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                           "WHERE i.indrelid = to_regclass(%s) AND i.indisprimary "
                           "ORDER BY a.attnum", (f"public.{TABLE}",))
    trig = db.query(dbname, "SELECT t.tgname, pg_get_triggerdef(t.oid), p.prosrc "
                            "FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid "
                            "WHERE t.tgrelid = to_regclass(%s) AND NOT t.tgisinternal "
                            "ORDER BY t.tgname", (f"public.{TABLE}",))
    try:
        mig = db.query(dbname, "SELECT name FROM django_migrations WHERE app = %s "
                               "ORDER BY name DESC LIMIT 1", (APP_ID,))
    except db.psycopg.errors.UndefinedTable:
        mig = []   # unknown, recorded as null
    state = {
        "app_id": APP_ID,
        "table": TABLE,
        "table_exists": bool(cols),
        "columns": {c[0]: {"type": c[1], "nullable": c[2] == "YES"} for c in cols},
        "primary_key": [k[0] for k in key],
        "triggers": [t[0] for t in trig],
        "tickets_migration": mig[0][0] if mig else None,
        "schema_hash": hashlib.sha256(repr((cols, key, trig)).encode()).hexdigest()[:16],
    }
    log.scope["schema_state"] = state
    return state


def _rows(dbname: str, column: str) -> tuple[list[tuple], str | None]:
    """Every (id, value), or the reason the column cannot be read. A lost connection still raises."""
    if column not in (OLD, NEW):
        raise ValueError(f"unexpected column {column!r}")
    try:
        return db.query(dbname, f"SELECT id, {column} FROM public.{TABLE} ORDER BY id"), None
    except db.psycopg.errors.ProgrammingError as exc:
        return [], str(exc).splitlines()[0]


def _schema(ctx: Context, stage: str, present: tuple[str, ...], absent: tuple[str, ...] = (),
            mandatory: str | None = None) -> dict:
    state = introspect(ctx.log, ctx.dbname)
    cols = state["columns"]
    wrong = {c: cols.get(c) for c in present if cols.get(c) != {"type": "text", "nullable": True}}
    still = [c for c in absent if c in cols]
    key_ok = (state["primary_key"] == ["id"]
              and cols.get("id", {}).get("type") in ("integer", "bigint"))
    ctx.check(f"{stage}.columns", not wrong and not still and key_ok, app_version="database",
              mandatory=mandatory,
              expected={"nullable_text": list(present), "absent": list(absent),
                        "primary_key": ["id"]},
              observed={"missing_or_wrong": wrong, "still_present": still,
                        "table_exists": state["table_exists"],
                        "primary_key": state["primary_key"]})
    return state


def _preserved(ctx: Context, stage: str, column: str) -> bool:
    """The column holds exactly the expected value of every ticket, and there is no other ticket."""
    rows, error = _rows(ctx.dbname, column)
    actual = dict(rows)
    missing = [pk for pk in ctx.expected if pk not in actual]
    extra = [pk for pk in actual if pk not in ctx.expected]
    wrong = [pk for pk in ctx.expected if pk in actual and actual[pk] != ctx.expected[pk]]
    duplicates = len(rows) - len(actual)
    nothing = not ctx.seed_rows or not ctx.expected
    return ctx.check(
        f"{stage}.preservation.{column}",
        not (nothing or error or missing or extra or wrong or duplicates),
        app_version="database", mandatory=f"preservation.{column}",
        outcome="error" if nothing else None,
        error="no seeded rows to preserve, so nothing was tested" if nothing else error,
        expected={"column": column, "rows": len(ctx.expected), "missing": 0, "unexpected": 0,
                  "mismatched": 0, "duplicates": 0},
        observed={"column": column, "rows": None if error else len(rows), "missing": len(missing),
                  "unexpected": len(extra), "mismatched": len(wrong), "duplicates": duplicates},
        examples=[{"id": pk, "expected": ctx.expected.get(pk), "actual": actual.get(pk)}
                  for pk in (missing + wrong + extra)[:5]])


def _exercise(ctx: Context, name: str, writer: str, op: str, readers: tuple[str, ...],
              mandatory: str | None = None) -> bool:
    """Write or create text, empty and null memos in one application; each reader must return them.
    A request that fails is a failed check; an application that is not running is an error."""
    ctx.values_made += 1
    trace, error, outcome = [], None, None
    for value in (f"{writer} {op} {ctx.values_made} Ünïcødé ✓ 配達 \"q\" ;--", "", None):
        step = {"app": writer, "op": op, "id": ctx.target if op == "write" else None,
                "value": value, "reads": {}}
        trace.append(step)
        doing = "liveness check"
        try:
            down = [a for a in dict.fromkeys((writer, *readers)) if not ctx.servers[a].alive()]
            if down:
                error, outcome = f"not running: {', '.join(down)}", "error"
                break
            doing = f"{writer} {op}"
            if op == "create":
                pk = ctx.servers[writer].create(value)
                if type(pk) is not int or pk in ctx.expected:
                    raise ValueError(f"create returned {pk!r}, not a new ticket id")
                if ctx.target is None:
                    ctx.target = pk
            else:
                pk = ctx.target
                if pk is None:
                    raise ValueError("no ticket to write, because creating one failed")
                ctx.servers[writer].write(pk, value)
            step["id"] = pk
            ctx.expected[pk] = value
            for reader in readers:
                doing = f"{reader} read"
                got = step["reads"][reader] = ctx.servers[reader].read(pk)
                if got != value:
                    raise ValueError(f"got {got!r}, expected {value!r}")
        except Exception as exc:   # an HTTP failure is evidence about the plan, not a crash
            error = f"{doing}: {type(exc).__name__}: {exc}"
            break
    apps = {writer, *readers}
    return ctx.check(name, error is None, provenance=MANUAL, steps=trace, mandatory=mandatory,
                     app_version="both" if len(apps) == 2 else writer, outcome=outcome,
                     error=error, expected={"all_steps_ok": True, "steps": 3},
                     observed={"all_steps_ok": error is None, "steps": len(trace), "error": error})


def _smoke(ctx: Context, stage: str, mandatory: str | None = None) -> None:
    """Every application that should be running creates and writes; all of them read it back."""
    live = tuple(a for a, on in (("old", not ctx.is_retired), ("new", ctx.is_deployed)) if on)
    for writer in live:
        for op in ("create", "write"):
            _exercise(ctx, f"{stage}.{writer}_{op}", writer, op, live, mandatory)


def _old_stopped(ctx: Context, stage: str) -> None:
    alive = bool(ctx.servers["old"].alive())
    ctx.check(f"{stage}.old_stopped", not alive, app_version="old", mandatory="old_stopped",
              expected={"old_alive": False}, observed={"old_alive": alive})


def start(log: RunLog, dbname: str, sc, new_version: str, servers: dict,
          template_db: str) -> Context:
    """Bind the evidence scope, snapshot the seed, then use the old application once."""
    from . import ticket_app

    sources = {"old": ticket_app.source_hash(sc.old_version),
               "new": ticket_app.source_hash(new_version)}
    ctx = Context(log, dbname, servers, new_version, sources, first=len(log.checks))
    # Bundled versions have no commit of their own; `app_sources` identifies them instead.
    log.scope["app_commits"] = {"old": None, "new": None}
    state = introspect(log, dbname)
    rows, error = _rows(dbname, OLD)
    snap = None
    if error is None:
        content = json.dumps([APP_ID, TABLE, state["schema_hash"], rows], ensure_ascii=False)
        snap = f"tickets:{hashlib.sha256(content.encode()).hexdigest()[:16]}"
    log.scope["database_snapshot_id"] = snap
    earlier = {a: s for a, s in log.start_states.items() if a != log.attempt_id}
    if snap:
        log.start_states[log.attempt_id] = snap
    log.event("start_state", app_id=APP_ID, table=TABLE, template_db=template_db, run_db=dbname,
              database_snapshot_id=snap, schema_state=state,
              apps={"old": {"version": sc.old_version, "source_sha256": sources["old"]},
                    "new": {"version": new_version, "source_sha256": sources["new"]}})
    differing = sorted(a for a, s in earlier.items() if s != snap)
    ctx.check("start_state.equivalent", snap is not None and not differing,
              app_version="database", check_type="execution", error=error,
              expected={"database_snapshot_id": sorted(set(earlier.values())) or [snap]},
              observed={"database_snapshot_id": snap, "differs_from": differing})

    ctx.expected, ctx.seed_rows = dict(rows), len(rows)
    ctx.check("S0.seed_not_empty", bool(rows), app_version="database", check_type="execution",
              expected={"minimum_rows": 1}, observed={"rows": None if error else len(rows)})
    _schema(ctx, "S0", (OLD,), (NEW,))
    _smoke(ctx, "S0")
    _preserved(ctx, "S0", OLD)
    return ctx


def after_sql(ctx: Context, st: dict) -> None:
    sid, phase = st["id"], st["phase"]
    if phase == "contract":
        _old_stopped(ctx, sid)
        _schema(ctx, sid, (NEW,), (OLD,), mandatory="final_columns")
        _preserved(ctx, sid, NEW)
        _smoke(ctx, sid, mandatory="new_after_contract")
        return
    # Expand may take several stages, so the new column is due once something fills or uses it.
    needed = () if ctx.is_retired else (OLD,)
    if phase == "backfill" or ctx.is_deployed:
        needed += (NEW,)
    _schema(ctx, sid, needed)
    for column in needed:
        _preserved(ctx, sid, column)
    _smoke(ctx, sid)


def read_schema(database: DatabaseAdapter, dbname: str) -> tuple[dict | None, str | None]:
    """The run database's schema objects, or why they could not be read. The reason leaves out the
    server's message, which can quote definitions or connection details."""
    try:
        return database.schema_objects(dbname, (MIGRATION_LEDGER,)), None
    except Exception as exc:
        state = getattr(exc, "sqlstate", None)
        return None, type(exc).__name__ + (f" (SQLSTATE {state})" if state else "")


def state_only(ctx: Context, sid: str, before: dict | None, after: dict | None,
               error: str | None = None) -> bool:
    """The deployed migration left the database schema as it was. An unread schema is an error."""
    if error is None and (before is None or after is None):
        error = "schema was not read"
    changes = None if error else schema_changes(before, after)
    altered = None if error else any(changes.values())
    return ctx.check(
        f"{sid}.django_migration_is_state_only", altered is False, app_version="new",
        outcome="error" if error else None,
        error=f"schema not compared: {error}" if error else None,
        msg="compares schema definitions just before and after the migration, without "
            f"{MIGRATION_LEDGER}; rows, permissions, policies, rules and comments are not checked",
        expected={"alters_schema": False},
        observed={"alters_schema": altered, "read_before": before is not None,
                  "read_after": after is not None, **(changes or {})})


def deployed(ctx: Context, sid: str) -> None:
    """Both versions are live: each must read what the other writes, and both columns must agree."""
    ctx.is_deployed = True
    _schema(ctx, sid, (OLD, NEW))
    for case, (writer, op) in CASES.items():
        reader = "new" if writer == "old" else "old"
        _exercise(ctx, f"case.{case}", writer, op, (reader,), mandatory=f"case.{case}")
    for column in (OLD, NEW):
        _preserved(ctx, sid, column)


def retired(ctx: Context, sid: str) -> None:
    ctx.is_retired = True
    _old_stopped(ctx, sid)
    if ctx.new_version == VERSIONS["apply"]:   # no contract stage follows
        _schema(ctx, sid, (NEW,), (OLD,), mandatory="final_columns")
    else:
        _schema(ctx, sid, (NEW,))
    _preserved(ctx, sid, NEW)
    _smoke(ctx, sid, mandatory="new_after_retire")


def finish(ctx: Context) -> bool:
    """Check the final state, then require that every mandatory check ran. True: nothing failed."""
    _schema(ctx, "final", (NEW,), (OLD,))
    _preserved(ctx, "final", NEW)
    mine = [c for c in ctx.log.checks[ctx.first:] if c["attempt_id"] == ctx.log.attempt_id]
    needed = MANDATORY
    if ctx.new_version != VERSIONS["apply"]:
        needed += ("new_after_contract",)
    counts = {m: sum(c.get("mandatory") == m and c["outcome"] != "skipped" for c in mine)
              for m in needed}
    not_run = [m for m, n in counts.items() if not n]
    skipped = [c["name"] for c in mine if c["outcome"] == "skipped"]
    ran = ctx.check("mandatory_checks_ran", not not_run and not skipped, check_type="execution",
                    error=f"did not run: {not_run + skipped}" if not_run or skipped else None,
                    expected={"not_run": [], "skipped": []},
                    observed={"counts": counts, "not_run": not_run, "skipped": skipped})
    return ran and all(c["outcome"] == "pass" for c in mine)
