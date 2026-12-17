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
