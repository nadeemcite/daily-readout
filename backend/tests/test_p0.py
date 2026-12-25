import sqlite3

import pytest

from readout import db, secrets
from readout.config import local_tz
from datetime import date


def test_migrations_sqlite_idempotent():
    conn = db.connect("sqlite:///:memory:")
    assert db.migrate(conn, "sqlite") == ["0001_init", "0002_wishes", "0003_wishes_source_edition_only", "0004_p2_generator", "0005_p3_responses", "0006_users", "0007_categories", "0008_revision", "0009_questions"]
    assert db.migrate(conn, "sqlite") == []
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"editions", "items", "responses", "words", "streaks", "wishes", "schema_migrations"} <= tables


def test_schema_constraints():
    conn = db.connect("sqlite:///:memory:")
    db.migrate(conn, "sqlite")
    conn.execute("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-16', 1, '{}')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO editions (edition_date, edition_no, content, kind) VALUES ('2026-12-17', 2, '{}', 'bogus')")
    with pytest.raises(sqlite3.IntegrityError):  # FK enforced
        conn.execute("INSERT INTO items (edition_id, section, kind, payload) VALUES (999, 'word_wall', 'word', '{}')")


def test_postgres_rendering_has_no_placeholders():
    files = db.migration_files("postgres")
    assert not any(p.name.endswith(".sqlite.sql") for _, p in files)
    for _, path in files:
        sql = db.render_sql(path.read_text(), "postgres")
        assert "{{" not in sql
    assert {v for v, _ in files} == {v for v, _ in db.migration_files("sqlite")}


def test_secret_env_first_and_masked(monkeypatch):
    monkeypatch.setenv("READOUT_OLLAMA_API_KEY", "s3cr3t-value")
    v = secrets.get_secret("ollama_api_key", use_gsm=False)
    assert v == "s3cr3t-value" and "s3cr3t" not in repr(v)
    assert secrets.status()["ollama_api_key"] == "env"


def test_secret_missing_message_has_no_value(monkeypatch):
    monkeypatch.delenv("READOUT_OPENAI_API_KEY", raising=False)
    with pytest.raises(secrets.MissingSecret) as e:
        secrets.get_secret("openai_api_key", use_gsm=False)
    assert "READOUT_OPENAI_API_KEY" in str(e.value)
    assert secrets.get_secret("openai_api_key", required=False, use_gsm=False) is None


def test_no_secret_values_in_config():
    from readout.config import load_config
    for ref in load_config()["secrets"].values():
        assert set(ref) == {"env", "gsm"}


def test_timezone_switch():
    assert str(local_tz(date(2026, 12, 20))) == "Asia/Bangkok"
    assert str(local_tz(date(2026, 12, 21))) == "Asia/Kolkata"


def test_wishes_table():
    conn = db.connect("sqlite:///:memory:")
    db.migrate(conn, "sqlite")
    conn.execute("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-16', 1, '{}')")
    conn.execute("INSERT INTO wishes (text) VALUES ('How does speculative decoding work?')")
    conn.execute("INSERT INTO wishes (text, priority) VALUES ('What is RLHF?', 'high')")
    row = conn.execute("SELECT source, priority, status, used_in_edition, added_at FROM wishes WHERE id = 1").fetchone()
    assert tuple(row)[:4] == ("edition", "normal", "queued", None) and row["added_at"]
    order = [r[0] for r in conn.execute(
        "SELECT id FROM wishes WHERE status = 'queued' "
        "ORDER BY CASE priority WHEN 'high' THEN 0 ELSE 1 END, added_at, id")]
    assert order == [2, 1]  # high priority first, then oldest
    conn.execute("UPDATE wishes SET status = 'used', used_in_edition = 1 WHERE id = 2")
    for bad in ("INSERT INTO wishes (text, priority) VALUES ('x', 'urgent')",
                "INSERT INTO wishes (text, status) VALUES ('x', 'done')",
                "INSERT INTO wishes (text, source) VALUES ('x', 'todoist')",
                "INSERT INTO wishes (text, source) VALUES ('x', 'bob')",
                "INSERT INTO wishes (text, source) VALUES ('x', 'manual')",
                "INSERT INTO wishes (text) VALUES ('   ')",
                "INSERT INTO wishes (text, used_in_edition) VALUES ('x', 999)"):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(bad)
    conn.execute("DELETE FROM editions WHERE id = 1")
    assert conn.execute("SELECT used_in_edition FROM wishes WHERE id = 2").fetchone()[0] is None


def test_0003_keeps_existing_wishes():
    """Rows written under 0002 survive the 0003 rebuild, re-labelled as 'edition'."""
    conn = db.connect("sqlite:///:memory:")
    cur = conn.cursor()
    cur.execute(db.render_sql("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP)", "sqlite"))
    for version, path in db.migration_files("sqlite")[:2]:
        for stmt in db._statements(db.render_sql(path.read_text(), "sqlite")):
            cur.execute(stmt)
        cur.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
    cur.execute("INSERT INTO wishes (text, source, priority) VALUES ('old wish', 'bob', 'high')")
    conn.commit()
    assert db.migrate(conn, "sqlite") == ["0003_wishes_source_edition_only", "0004_p2_generator", "0005_p3_responses", "0006_users", "0007_categories", "0008_revision", "0009_questions"]
    assert tuple(conn.execute("SELECT text, source, priority FROM wishes").fetchone()) == ("old wish", "edition", "high")
    idx = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='wishes'")}
    assert "idx_wishes_queue" in idx
