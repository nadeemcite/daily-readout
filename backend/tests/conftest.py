"""Shared fixtures: a synthetic edition token, so tests never read the real secret."""

import pytest

TEST_TOKEN = "test-edition-token-not-real"
AUTH = {"X-Readout-Token": TEST_TOKEN}


TEST_CLIENT_ID = "1234567890-testclientidnotreal.apps.googleusercontent.com"
TEST_CLIENT_SECRET = "test-client-secret-not-real"
TEST_SESSION_SECRET = "test-session-secret-not-real"


@pytest.fixture(autouse=True)
def _edition_token(monkeypatch):
    """Synthetic edition token + Google OAuth client + session key; Secret Manager is never called."""
    from readout import auth, secrets

    monkeypatch.setenv("READOUT_EDITION_TOKEN", TEST_TOKEN)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", TEST_CLIENT_ID)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", TEST_CLIENT_SECRET)
    monkeypatch.setenv("READOUT_SESSION_SECRET", TEST_SESSION_SECRET)
    for k in ("PUBLIC_BASE_URL", "READOUT_ALLOWED_EMAILS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(secrets, "_from_gsm", lambda name: None)
    auth.clear_caches()
    yield
    auth.clear_caches()


@pytest.fixture(autouse=True)
def _automation_state(tmp_path, monkeypatch):
    """P5: alerts, status, arm switch, locks and Todoist ids go to a temp dir (never the real data/)."""
    from readout import alerts, todoist

    d = tmp_path / "automation"
    d.mkdir()
    monkeypatch.setattr(alerts, "ALERTS", d / "alerts.jsonl")
    monkeypatch.setattr(alerts, "STATUS", d / "status.json")
    monkeypatch.setattr(alerts, "ARM", d / "automation.json")
    monkeypatch.setattr(alerts, "LOCK", d / "automation.lock")
    monkeypatch.setattr(todoist, "STATE", d / "todoist.json")
    yield


@pytest.fixture(autouse=True)
def _private_db(tmp_path, monkeypatch):
    """Every test gets its own migrated SQLite DB by default: tests never reach the real database."""
    from readout.store import Store

    url = f"sqlite:///{tmp_path / 'default.sqlite3'}"
    monkeypatch.setenv("READOUT_DB_URL", url)
    Store.open(url).close()
    yield url
