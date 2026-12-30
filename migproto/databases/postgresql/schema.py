"""Definitions of the user objects in one run database, for comparing a schema with itself later.

Read from the system catalogs in one read-only snapshot. Table rows and sequence positions are never
read. Definitions can contain literals, so only their hashes leave this module.

Not covered: permissions, owners, row security policies, rewrite rules, comments, extensions,
extended statistics, storage settings of columns, and event triggers."""

import hashlib

import psycopg

from . import db
from ...core.config import PG_HOST

_USER = "n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'"

# Each row: oid of the table it belongs to (0: none), kind, qualified name, then its definition.
_QUERIES = (
    f"""SELECT 0::oid, 'schema', quote_ident(n.nspname) FROM pg_namespace n WHERE {_USER}""",
    f"""SELECT c.oid,
               CASE c.relkind WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized view'
                              WHEN 'S' THEN 'sequence' WHEN 'f' THEN 'foreign table'
                              WHEN 'c' THEN 'type' ELSE 'table' END,
               c.oid::regclass::text, c.relkind::text, c.relpersistence::text, c.reloptions,
               c.relrowsecurity, c.relforcerowsecurity, c.relreplident::text,
               CASE WHEN c.relkind IN ('v', 'm') THEN pg_get_viewdef(c.oid) END,
               CASE WHEN c.relkind = 'p' THEN pg_get_partkeydef(c.oid) END,
               pg_get_expr(c.relpartbound, c.oid),
               ARRAY(SELECT h.inhparent::regclass::text FROM pg_inherits h
                     WHERE h.inhrelid = c.oid ORDER BY h.inhseqno),
               s.seqtypid::regtype::text, s.seqstart, s.seqincrement, s.seqmin, s.seqmax,
               s.seqcache, s.seqcycle
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_sequence s ON s.seqrelid = c.oid
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f', 'c') AND {_USER}""",
    f"""SELECT c.oid, 'column', c.oid::regclass::text || '.' || quote_ident(a.attname), a.attnum,
               format_type(a.atttypid, a.atttypmod), a.attnotnull, a.attidentity::text,
               a.attgenerated::text, a.attcollation::regcollation::text,
               pg_get_expr(d.adbin, d.adrelid)
        FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        WHERE a.attnum > 0 AND NOT a.attisdropped
          AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'c') AND {_USER}""",
    f"""SELECT i.indrelid, 'index', i.indexrelid::regclass::text, pg_get_indexdef(i.indexrelid),
               i.indisvalid, i.indisready, i.indisprimary, i.indisreplident, i.indisclustered
        FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {_USER}""",
    f"""SELECT k.conrelid, 'constraint',
               CASE WHEN k.conrelid <> 0 THEN k.conrelid::regclass::text
                    ELSE k.contypid::regtype::text END || '.' || quote_ident(k.conname),
               k.contype::text, pg_get_constraintdef(k.oid)
        FROM pg_constraint k JOIN pg_namespace n ON n.oid = k.connamespace WHERE {_USER}""",
    f"""SELECT g.tgrelid, 'trigger', g.tgrelid::regclass::text || '.' || quote_ident(g.tgname),
               pg_get_triggerdef(g.oid), g.tgenabled::text
        FROM pg_trigger g JOIN pg_class c ON c.oid = g.tgrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE NOT g.tgisinternal AND {_USER}""",
    f"""SELECT 0::oid, 'function', p.oid::regprocedure::text, p.prokind::text,
               CASE WHEN p.prokind <> 'a' THEN pg_get_functiondef(p.oid) END
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE {_USER}""",
    f"""SELECT 0::oid, 'type', t.oid::regtype::text, t.typtype::text, t.typnotnull, t.typdefault,
               format_type(t.typbasetype, t.typtypmod),
               ARRAY(SELECT e.enumlabel::text FROM pg_enum e WHERE e.enumtypid = t.oid
                     ORDER BY e.enumsortorder)
        FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE t.typtype IN ('e', 'd', 'r') AND {_USER}""",
)

# A table and the sequences it owns.
_TABLE_OIDS = """
    SELECT to_regclass(%(table)s)::oid
    UNION
    SELECT d.objid FROM pg_depend d JOIN pg_class c ON c.oid = d.objid AND c.relkind = 'S'
    WHERE d.classid = 'pg_class'::regclass AND d.refclassid = 'pg_class'::regclass
      AND d.refobjid = to_regclass(%(table)s)::oid AND d.deptype IN ('a', 'i')"""


def schema_objects(dbname: str, ignore_tables: tuple[str, ...] = (),
                   timeout_s: int = 10) -> dict[str, str]:
    """{"index public.x": hash of its definition, ...} for a disposable run database.
    `ignore_tables` are schema-qualified; everything attached to them is left out."""
    db.guard_target(PG_HOST, dbname)
    objects = {}
    with db.connect(dbname, autocommit=False) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        conn.execute(f"SET LOCAL statement_timeout = '{int(timeout_s)}s'")
        # With an empty path PostgreSQL prints every user object with its schema.
        conn.execute("SELECT set_config('search_path', '', true)")
        ignored = {row[0] for table in ignore_tables
                   for row in conn.execute(_TABLE_OIDS, {"table": table}).fetchall()}
        for query in _QUERIES:
            for table, kind, name, *definition in conn.execute(query).fetchall():
                if table not in ignored:
                    objects[f"{kind} {name}"] = hashlib.sha256(
                        repr(definition).encode()).hexdigest()
    return objects
