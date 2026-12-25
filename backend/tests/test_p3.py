"""Script-token auth, graders (fake transports), speech-to-text and Read-aloud stumbles. All data is synthetic."""

from __future__ import annotations

import json

import pytest
from conftest import AUTH, TEST_TOKEN
from fastapi.testclient import TestClient

from readout import app as appmod
from readout import auth, grading, llm
from readout.store import Store


# ---------------------------------------------------------------- fixtures
class Grader:
    """Fake Ollama for the graders: answers sentence/interview prompts with valid JSON
    (or junk for the first `bad` calls)."""

    def __init__(self, bad=0, sentence="correct", stars=4):
        self.calls, self.bad, self.sentence, self.stars = [], bad, sentence, stars

    def __call__(self, body):
        self.calls.append(body)
        user = body["messages"][1]["content"]
        if len(self.calls) <= self.bad:
            return {"message": {"content": "not json"}, "prompt_eval_count": 5, "eval_count": 2, "done_reason": "stop"}
        if "Target word:" in user:
            out = {"result": self.sentence, "feedback": "Lovely use of the word.", "better": None}
        else:
            out = {"score": self.stars, "missed": ["mention the trade-off"], "nice": "Clear structure."}
        return {"message": {"content": json.dumps(out)}, "prompt_eval_count": 120, "eval_count": 30, "done_reason": "stop"}


# ---------------------------------------------------------------- auth (Google sign-in; see test_oauth.py)
def test_unauthenticated_is_sent_to_login():
    c = TestClient(appmod.app, base_url="https://testserver", follow_redirects=False)
    r = c.get("/e/2026-12-16/")
    assert r.status_code == 302 and r.headers["location"] == "/login?next=%2Fe%2F2026-12-16%2F"
    assert "meticulous" not in r.text.lower()
    assert c.get("/").status_code == 302  # index lists words: gated too
    r = c.get("/api/home")
    assert r.status_code == 401 and r.json()["ok"] is False and r.json()["login"] == "/login"
    for path in ("/api/answer", "/api/revise", "/api/read", "/api/speak"):
        assert c.post(path, json={}).status_code == 401, path
    assert c.get("/healthz").status_code == 200
    assert c.get("/assets/css/fonts.css").status_code == 200
    assert c.get("/assets/css/fonts.css").status_code == 200  # the login page's fonts load signed out
    assert c.get("/login").status_code == 200


def test_token_query_no_longer_logs_in():
    c = TestClient(appmod.app, base_url="https://testserver", follow_redirects=False)
    r = c.get(f"/e/2026-12-16/?t={TEST_TOKEN}")
    assert r.status_code == 302 and r.headers["location"].startswith("/login")
    assert "set-cookie" not in r.headers
    assert c.get("/e/2026-12-16/", headers={"X-Readout-Token": TEST_TOKEN + "x"}).status_code == 302
    c.cookies.set(auth.cookie_name(), "0" * 64)  # an old-style token-HMAC cookie is no longer valid
    assert c.get("/e/2026-12-16/").status_code == 302


def test_script_header_token_still_works():
    c = TestClient(appmod.app, base_url="https://testserver")
    assert c.get("/api/home", headers=AUTH).status_code == 200
    assert c.get("/api/home", headers=AUTH).status_code == 200


def test_fails_closed_without_keys(monkeypatch):
    import functools

    monkeypatch.delenv("READOUT_SESSION_SECRET")
    for f in ("edition_token", "client_secret"):
        monkeypatch.setattr(auth, f, functools.lru_cache(maxsize=1)(lambda: None))
    assert auth.session_key() is None and auth.session_value("nadeem.sajjad.1991@gmail.com") is None
    assert auth.session_email("anything.deadbeef") is None and auth.start("/") is None
    c = TestClient(appmod.app, base_url="https://testserver", follow_redirects=False)
    assert c.get("/e/2026-12-16/", headers={"x-readout-token": "anything"}).status_code == 302
    assert c.get("/auth/google").headers["location"] == "/login?error=config"


def test_failed_script_tokens_rate_limited(monkeypatch):
    monkeypatch.setattr(appmod, "AUTH_FAILS", appmod.RateLimiter(((10, 600),)))
    c = TestClient(appmod.app, follow_redirects=False)
    h = {"cf-connecting-ip": "203.0.113.50"}
    codes = [c.get("/api/home", headers={**h, "X-Readout-Token": f"guess{i}"}).status_code
             for i in range(11)]
    assert codes == [401] * 10 + [429]
    assert c.get("/api/home", headers={**AUTH, "cf-connecting-ip": "198.51.100.7"}).status_code == 200


def test_cross_site_post_refused():
    c = TestClient(appmod.app, headers=AUTH)
    r = c.post("/api/answer", json={"id": 1}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


# ---------------------------------------------------------------- response API


# ---------------------------------------------------------------- graders
def test_grader_retries_second_model_then_rules_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LOG_FILE", tmp_path / "llm.jsonl")
    g = Grader(bad=1)
    out = grading.grade_sentence("quorum", "minimum members", "We had a quorum today, so we voted.", transport=g)
    assert out.model == "deepseek-v4.1-flash" and out.data["result"] == "correct" and len(g.calls) == 2
    assert "rejected" in g.calls[1]["messages"][1]["content"]
    g2 = Grader(bad=9)
    out = grading.grade_interview("Why cache?", ["speed", "memory"], "Because it is faster " * 12, transport=g2)
    assert out.model == "rules" and out.data["score"] == 3 and len(g2.calls) == 2 and out.errors


# ---------------------------------------------------------------- read-aloud
STORY = "The quick brown fox jumps over the lazy dog. It ran 23 miles home, and slept well."


def test_find_stumbles_skips_misreads_and_unread_tail():
    r = grading.find_stumbles(STORY, "The quick brown fox jumps over the dog. It ran twenty three miles")
    assert r["stumbles"] == ["lazy"] and r["stumble_idx"] == [7]
    assert r["coverage"] < 1 and r["read_words"] == 13  # 'home, and slept well' not read: not stumbles
    r = grading.find_stumbles(STORY, "the quick brown brown fox jumps over the lazy dog it ran twenty three miles home and slept well")
    assert r["stumbles"] == ["brown"] and r["coverage"] == 1.0  # the repeated word
    assert grading.find_stumbles(STORY, "")["coverage"] == 0.0


def test_find_stumbles_long_pause_and_points():
    words = [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.3} for i, w in enumerate("The quick brown fox".split())]
    words.append({"word": "jumps", "start": 4.0, "end": 4.3})
    r = grading.find_stumbles("The quick brown fox jumps", "", words)
    assert r["stumbles"] == ["jumps"]
    assert grading.read_points(1.0, 1.0) == 2.0 and grading.read_points(0.4, 1.0) == 1.0


def test_transcribe_logs_cost_and_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "LOG_FILE", tmp_path / "llm.jsonl")
    st = Store.open()
    tr = grading.transcribe(b"x" * 2000, "audio/webm", seconds=30, store=st,
                            transport=lambda a, ct: {"text": "hello", "duration": 60.0, "words": [], "_model": "whisper-1"})
    assert tr["text"] == "hello"
    row = st.one("SELECT model, cost_usd, ok FROM llm_calls WHERE purpose = 'stt'")
    per_min = float(grading.settings()["stt"]["usd_per_minute"])
    assert row["model"] == "whisper-1" and float(row["cost_usd"]) == pytest.approx(per_min) and row["ok"]

    def boom(a, ct):
        raise grading.STTError("HTTP 500")
    with pytest.raises(grading.STTError):
        grading.transcribe(b"x" * 2000, "audio/webm", seconds=30, store=st, transport=boom)


# ---------------------------------------------------------------- submit, streaks, badges, SR
