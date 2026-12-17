"""Thin dialect-neutral query helper over sqlite3 / psycopg (write SQL with `?` placeholders)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from . import db


class Store:
    def __init__(self, conn: Any, dialect: str):
        self.conn, self.dialect = conn, dialect

    @classmethod
    def open(cls, url: str | None = None, *, migrate: bool = True) -> "Store":
        url = url or db.database_url()
        d = db.dialect_of(url)
        s = cls(db.connect(url), d)
        if migrate:
            db.migrate(s.conn, d)
            from .users import ensure_owner

            ensure_owner(s)  # pre-multi-user rows (user_id NULL) belong to the owner
        return s

    def _sql(self, sql: str) -> str:
        sql = db.render_sql(sql, self.dialect) if "{{" in sql else sql
        return sql.replace("?", "%s") if self.dialect == "postgres" else sql

    def _cur(self, sql: str, params: tuple | list = ()) -> Any:
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        return cur

    def all(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        cur = self._cur(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def one(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def val(self, sql: str, params: tuple | list = ()) -> Any:
        row = self._cur(sql, params).fetchone()
        return row[0] if row else None

    def run(self, sql: str, params: tuple | list = ()) -> int:
        return self._cur(sql, params).rowcount

    def insert(self, sql: str, params: tuple | list = ()) -> int:
        """INSERT ... ; returns the new id (uses RETURNING id on both dialects)."""
        return int(self._cur(sql.rstrip("; ") + " RETURNING id", params).fetchone()[0])

    def json_param(self) -> str:
        """Placeholder for a JSON column value (pass json.dumps(...))."""
        return "CAST(? AS JSONB)" if self.dialect == "postgres" else "?"

    def commit(self) -> None:
        self.conn.commit()

    def rollback(self) -> None:
        self.conn.rollback()

    def close(self) -> None:
        self.conn.close()


def as_date(v: Any) -> date | None:
    if v is None or isinstance(v, date) and not isinstance(v, datetime):
        return v
    if isinstance(v, datetime):
        return v.date()
    return date.fromisoformat(str(v)[:10])


def as_utc(v: Any) -> datetime | None:
    """TIMESTAMPTZ (psycopg) or SQLite 'YYYY-MM-DD HH:MM:SS' (UTC) -> aware datetime."""
    if v is None:
        return None
    if not isinstance(v, datetime):
        v = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return v if v.tzinfo else v.replace(tzinfo=timezone.utc)


def as_json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, (str, bytes)) else v
