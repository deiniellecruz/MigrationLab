"""SQL stand-in for the Saleor app server in runner tests."""

from migproto.apps.saleor.saleor_app import OpResult
from migproto.core.config import ADMIN_EMAIL
from migproto.databases.postgresql import db


class SqlApp:
    """Knows one column, like the Saleor version it stands for."""

    def __init__(self, role, version, port, dbname, log_path):
        self.role, self.db, self.up = role, dbname, False
        self.col = "note" if role == "old" else "customer_note"

    def start(self):
        self.up = True
        with db.connect(self.db) as conn:   # signing in to the API records the time
            conn.execute("UPDATE account_user SET last_login = now() WHERE email = %s",
                         (ADMIN_EMAIL,))

    def stop(self):
        self.up = False

    def alive(self):
        return self.up

    def _do(self, sql, *params):
        try:
            with db.connect(self.db) as conn:
                row = conn.execute(sql, params).fetchone()
            return OpResult(row is not None, value=row and row[0])
        except db.psycopg.Error as exc:
            return OpResult(False, error=str(exc))

    def read_note(self, pk):
        return self._do(f"SELECT {self.col} FROM account_user WHERE id = %s", pk)

    def write_note(self, pk, note):
        return self._do(f"UPDATE account_user SET {self.col} = %s, updated_at = now() "
                        "WHERE id = %s RETURNING id", note, pk)

    def rename_customer(self, pk, name):
        return self._do("UPDATE account_user SET first_name = %s, updated_at = now() "
                        "WHERE id = %s RETURNING id", name, pk)

    def create_customer(self, email, note, include_note=True):
        cols = [r[0] for r in db.query(self.db, "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'account_user' AND column_name NOT IN "
                "('id', 'email', 'uuid', 'note', 'customer_note', 'external_reference')")]
        names = ", ".join(cols)
        return self._do(f"INSERT INTO account_user (email, uuid, {self.col}, {names}) SELECT %s, "
                        f"gen_random_uuid(), %s, {names} FROM account_user ORDER BY id LIMIT 1 "
                        "RETURNING id", email, note)
