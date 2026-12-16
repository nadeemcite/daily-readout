import sqlite3

import pytest

from readout import db, secrets
from readout.config import local_tz
from datetime import date


def test_migrations_sqlite_idempotent():
    conn = db.connect("sqlite:///:memory:")
    assert db.migrate(conn, "sqlite") == ["0001_init"]
    assert db.migrate(conn, "sqlite") == []
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"editions", "items", "responses", "words", "streaks", "schema_migrations"} <= tables


def test_schema_constraints():
    conn = db.connect("sqlite:///:memory:")
    db.migrate(conn, "sqlite")
    conn.execute("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-16', 1, '{}')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO editions (edition_date, edition_no, content, kind) VALUES ('2026-12-17', 2, '{}', 'bogus')")
    with pytest.raises(sqlite3.IntegrityError):  # FK enforced
        conn.execute("INSERT INTO items (edition_id, section, kind, payload) VALUES (999, 'word_wall', 'word', '{}')")


def test_postgres_rendering_has_no_placeholders():
    for _, path in db.migration_files():
        sql = db.render_sql(path.read_text(), "postgres")
        assert "{{" not in sql and "JSONB" in sql and "TIMESTAMPTZ" in sql


def test_secret_env_first_and_masked(monkeypatch):
    monkeypatch.setenv("READOUT_TODOIST_TOKEN", "s3cr3t-value")
    v = secrets.get_secret("todoist_token", use_gsm=False)
    assert v == "s3cr3t-value" and "s3cr3t" not in repr(v)
    assert secrets.status()["todoist_token"] == "env"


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
