"""Tiny dialect-aware migration runner (SQLite now, Postgres later).

Migrations are plain SQL files in readout/migrations/NNNN_name.sql using a few
placeholders that are expanded per dialect:

  {{PK}}    auto-increment integer primary key
  {{JSON}}  JSON column (TEXT on SQLite, JSONB on Postgres)
  {{TS}}    timestamp column (TEXT ISO-8601 on SQLite, TIMESTAMPTZ on Postgres)

Everything else must be portable SQL (CHECK constraints, FKs, indexes, CURRENT_TIMESTAMP).
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from . import ROOT
from .config import load_config
from .secrets import get_secret

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

DIALECTS: dict[str, dict[str, str]] = {
    "sqlite": {"PK": "INTEGER PRIMARY KEY AUTOINCREMENT", "JSON": "TEXT", "TS": "TEXT"},
    "postgres": {"PK": "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY", "JSON": "JSONB", "TS": "TIMESTAMPTZ"},
}


def database_url() -> str:
    url = get_secret("db_url", required=False, use_gsm=True)
    return str(url) if url else load_config()["database"]["fallback_url"]


def dialect_of(url: str) -> str:
    if url.startswith("sqlite:"):
        return "sqlite"
    if url.startswith(("postgres://", "postgresql://")):
        return "postgres"
    raise ValueError("unsupported database URL scheme")


def render_sql(sql: str, dialect: str) -> str:
    subs = DIALECTS[dialect]
    return re.sub(r"\{\{(\w+)\}\}", lambda m: subs[m.group(1)], sql)


def connect(url: str | None = None) -> Any:
    url = url or database_url()
    d = dialect_of(url)
    if d == "sqlite":
        path = url.removeprefix("sqlite:///")
        if path != ":memory:":
            p = Path(path)
            if not p.is_absolute():
                p = ROOT / p
            p.parent.mkdir(parents=True, exist_ok=True)
            path = str(p)
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.row_factory = sqlite3.Row
        return conn
    import psycopg  # type: ignore[import-not-found]  # optional extra: readout[postgres]

    return psycopg.connect(url)  # sslrootcert etc. go in the URL query string


def migration_files() -> list[tuple[str, Path]]:
    files = sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    return [(f.stem, f) for f in files]


def migrate(conn: Any, dialect: str) -> list[str]:
    """Apply pending migrations; returns versions applied."""
    cur = conn.cursor()
    cur.execute(
        render_sql(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, "
            "applied_at {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP)",
            dialect,
        )
    )
    cur.execute("SELECT version FROM schema_migrations")
    done = {r[0] for r in cur.fetchall()}
    applied: list[str] = []
    for version, path in migration_files():
        if version in done:
            continue
        sql = render_sql(path.read_text(encoding="utf-8"), dialect)
        for stmt in _statements(sql):
            cur.execute(stmt)
        ph = "?" if dialect == "sqlite" else "%s"
        cur.execute(f"INSERT INTO schema_migrations (version) VALUES ({ph})", (version,))
        conn.commit()
        applied.append(version)
    return applied


def _statements(sql: str) -> list[str]:
    lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
