"""Tiny dialect-aware migration runner (SQLite now, Postgres later).

Migrations are plain SQL files in readout/migrations/NNNN_name.sql using a few
placeholders that are expanded per dialect:

  {{PK}}    auto-increment integer primary key
  {{JSON}}  JSON column (TEXT on SQLite, JSONB on Postgres)
  {{TS}}    timestamp column (TEXT ISO-8601 on SQLite, TIMESTAMPTZ on Postgres)

Everything else must be portable SQL (CHECK constraints, FKs, indexes, CURRENT_TIMESTAMP).
Non-portable steps use a per-dialect pair: NNNN_name.sqlite.sql / NNNN_name.postgres.sql.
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


def _redact(text: str, url: str) -> str:
    """Strip any credential fragments of `url` from an error message."""
    from urllib.parse import unquote, urlsplit

    parts = urlsplit(url)
    for piece in {url, parts.password or "", unquote(parts.password or ""), parts.username or ""}:
        if piece:
            text = text.replace(piece, "***")
    return text


def check(url: str | None = None) -> tuple[bool, str]:
    """Connect once and run a trivial query. Message never contains credentials."""
    url = url or database_url()
    d = dialect_of(url)
    try:
        conn = connect(url)
        cur = conn.cursor()
        if d == "postgres":
            cur.execute("SELECT current_database(), split_part(version(), ' ', 2), "
                        "(SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid())")
            db, ver, ssl = cur.fetchone()
            msg = f"postgres {ver}, database={db}, ssl={ssl}"
        else:
            cur.execute("SELECT sqlite_version()")
            msg = f"sqlite {cur.fetchone()[0]} (local fallback)"
        conn.close()
        return True, msg
    except Exception as exc:  # noqa: BLE001
        return False, _redact(f"{type(exc).__name__}: {exc}", url)


def migration_files(dialect: str | None = None) -> list[tuple[str, Path]]:
    """Ordered (version, path) pairs. A shared `NNNN_name.sql` serves every dialect; when a step
    can't be written portably, ship `NNNN_name.sqlite.sql` + `NNNN_name.postgres.sql` instead."""
    out: dict[str, Path] = {}
    for f in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        stem, _, suffix = f.stem.partition(".")
        if suffix and suffix not in DIALECTS:
            raise ValueError(f"unknown dialect suffix in {f.name}")
        if not suffix or suffix == dialect or (dialect is None and stem not in out):
            out[stem] = f
    return sorted(out.items())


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
    for version, path in migration_files(dialect):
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
