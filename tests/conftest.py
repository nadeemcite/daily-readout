"""Shared fixtures: a synthetic edition token, so tests never read the real secret."""

import pytest

TEST_TOKEN = "test-edition-token-not-real"
AUTH = {"X-Readout-Token": TEST_TOKEN}


@pytest.fixture(autouse=True)
def _edition_token(monkeypatch):
    from readout import auth

    monkeypatch.setenv("READOUT_EDITION_TOKEN", TEST_TOKEN)
    auth.edition_token.cache_clear()
    yield
    auth.edition_token.cache_clear()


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
