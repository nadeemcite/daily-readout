"""P3: edition-token auth + cookie flow, response API, graders (fake transports), Read-Aloud stumbles,
Submit & Score (streaks, badges, spaced repetition), rate limits. All data is synthetic."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from conftest import AUTH, TEST_TOKEN
from fastapi.testclient import TestClient
from test_p2 import BANK, LOG, Fake

from readout import app as appmod
from readout import auth, generator, grading, llm, picker, scoring, wordbank
from readout.store import Store

DAY = date(2026, 12, 18)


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


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A SQLite DB with a generated (fake-model) edition for DAY, and an authenticated client."""
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LOG_FILE", tmp_path / "llm.jsonl")
    monkeypatch.setattr(generator, "CONTENT_DIR", tmp_path / "editions")
    monkeypatch.setattr(generator, "_token_hash", lambda: "h" * 64)
    monkeypatch.setattr(scoring, "SUMMARY_DIR", tmp_path / "summaries")
    (tmp_path / "editions").mkdir()
    url = f"sqlite:///{tmp_path / 'r.sqlite3'}"
    st = Store.open(url)
    wordbank.import_bank(st, BANK, LOG)
    generator.generate(DAY, store=st, transport=Fake())
    grader = Grader()
    monkeypatch.setattr(llm, "_http_transport", grader)
    monkeypatch.setattr(appmod, "open_store", lambda: Store.open(url, migrate=False))
    for name in ("RESP_LIMIT", "GRADE_LIMIT", "STT_LIMIT", "AUTH_FAILS", "limiter"):
        monkeypatch.setattr(appmod, name, type(getattr(appmod, name))(getattr(appmod, name).limits))
    c = TestClient(appmod.app, headers=AUTH)
    c.st, c.grader, c.url = st, grader, url
    yield c
    st.close()


def post(c, key, answer, day=DAY):
    return c.post("/api/response", json={"date": day.isoformat(), "key": key, "answer": answer})


def n_responses(st):
    return st.val("SELECT COUNT(*) FROM responses")


# ---------------------------------------------------------------- auth (Google sign-in; see test_oauth.py)
def test_unauthenticated_is_sent_to_login():
    c = TestClient(appmod.app, base_url="https://testserver", follow_redirects=False)
    r = c.get("/e/2026-12-16/")
    assert r.status_code == 302 and r.headers["location"] == "/login?next=%2Fe%2F2026-12-16%2F"
    assert "meticulous" not in r.text.lower()
    assert c.get("/").status_code == 302  # index lists words: gated too
    r = c.get("/api/state?date=2026-12-16")
    assert r.status_code == 401 and r.json()["ok"] is False and r.json()["login"] == "/login"
    for path in ("/api/response", "/api/grade", "/api/submit", "/api/wish", "/api/read"):
        assert c.post(path, json={}).status_code == 401, path
    assert c.get("/healthz").status_code == 200
    assert c.get("/assets/js/edition.js").status_code == 200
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
    assert c.get("/e/2026-12-16/", headers=AUTH).status_code == 200
    assert c.get("/api/state?date=2026-12-16", headers=AUTH).status_code == 200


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
    codes = [c.get("/api/state?date=2026-12-16", headers={**h, "X-Readout-Token": f"guess{i}"}).status_code
             for i in range(11)]
    assert codes == [401] * 10 + [429]
    assert c.get("/e/2026-12-16/", headers={**AUTH, "cf-connecting-ip": "198.51.100.7"}).status_code == 200


def test_cross_site_post_refused():
    c = TestClient(appmod.app, headers=AUTH)
    r = c.post("/api/wish", json={"text": "hello there"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_link_command_never_has_a_token(capsys):
    from readout import cli

    assert cli.main(["link", "--date", "2026-12-18"]) == 0
    out = capsys.readouterr().out
    assert out.strip() == "https://read.devnadeem.com/e/2026-12-18/" and TEST_TOKEN not in out
    with pytest.raises(SystemExit):
        cli.main(["link", "--date", "2026-12-18", "--with-token"])  # the token link is gone


# ---------------------------------------------------------------- response API
def test_sentence_graded_stored_and_idempotent(env):
    ed = scoring.load_ctx(env.st, DAY).ed
    text = f"The committee needed a {ed.word_wall.word} before it could vote."
    r = post(env, "word", {"text": text})
    j = r.json()
    assert r.status_code == 200 and j["result"] == "correct" and j["score"] == 2.0 and j["stored"]
    assert j["graded_by"] == "glm-5.3-flash" and j["feedback"]["feedback"]
    body = env.grader.calls[0]
    assert body["think"] is False and body["options"]["temperature"] == 0.0 and body["options"]["num_predict"] == 500
    assert f"<s>{text}</s>" in body["messages"][1]["content"]
    assert post(env, "word", {"text": text}).json()["score"] == 2.0
    assert len(env.grader.calls) == 1 and n_responses(env.st) == 1  # same sentence: no new call, one row
    env.grader.sentence = "close"
    assert post(env, "word", {"text": text + " Again."}).json()["result"] == "close"
    assert n_responses(env.st) == 1
    assert env.st.val("SELECT COUNT(*) FROM llm_calls WHERE purpose = 'grade_sentence'") == 2


def test_sentence_without_the_word_is_missed_without_a_model_call(env):
    j = post(env, "word", {"text": "I went to the market and bought apples."}).json()
    assert j["result"] == "missed" and j["score"] == 0 and j["graded_by"] == "rules" and env.grader.calls == []


def test_interview_one_shot_unlocks_model_answer(env):
    text = "I would cache the keys and values so each new token only computes its own projections. " * 2
    j = post(env, "interview", {"text": text}).json()
    assert j["feedback"]["stars"] == 4 and j["score"] == 3.2 and j["max"] == 4.0
    assert j["model_answer"] == ["a", "b", "c"] and j["feedback"]["missed"] == ["mention the trade-off"]
    again = post(env, "interview", {"text": "a totally different second try " * 5}).json()
    assert again["already"] and again["feedback"]["stars"] == 4 and len(env.grader.calls) == 1
    state = env.get(f"/api/state?date={DAY}").json()
    assert state["responses"]["interview"]["model_answer"] == ["a", "b", "c"]


def test_model_answer_not_in_static_html(env, tmp_path):
    from readout import render

    ed = scoring.load_ctx(env.st, DAY).ed
    ed.interview.model_answer[:] = ["SECRET-POINT-ONE", "SECRET-POINT-TWO"]
    html = render.render_edition(ed, tmp_path).read_text()
    assert "SECRET-POINT" not in html and 'id="iv-model-list"' in html


def test_weak_interview_score_brings_topic_back(env):
    env.grader.stars = 2
    post(env, "interview", {"text": "not sure, maybe it is about speed " * 3})
    topic = json.loads(env.st.val("SELECT payload FROM items WHERE section = 'interview'"))["topic"]
    assert picker._interview_score(env.st, DAY, topic) == pytest.approx(2.0)
    t = picker.pick_topic(env.st, DAY + timedelta(days=3))
    assert t.id == topic and t.revisit


def test_deterministic_answers_scored_from_content(env):
    ed = scoring.load_ctx(env.st, DAY).ed
    q = ed.puzzle.quiz
    right0 = q[0].answer if q[0].type == "mcq" else q[0].answer
    j = post(env, "quiz", {"answers": {"0": right0}}).json()
    assert j["score"] == 1.0 and j["answer"]["right"] == {"0": True}
    wrong0 = (right0 + 1) % len(q[0].options) if q[0].type == "mcq" else "zzz"
    assert post(env, "quiz", {"answers": {"0": wrong0}}).json()["score"] == 1.0  # first answer counts
    words = scoring.placed_words(ed)
    assert post(env, "ws", {"found": [words[0], "NOTAWORD"]}).json()["answer"]["found"] == [words[0]]
    j = post(env, "ws", {"found": [words[0], words[1].lower()]}).json()
    assert j["answer"]["found"] == words[:2] and j["score"] == round(2 / len(words) * 4, 1)
    sp = ed.puzzle.spot_the_wrong_word
    assert post(env, "spot", {"picks": {"0": sp[0].wrong}}).json()["answer"]["right"] == {"0": True}
    assert post(env, "marks", {"tech": True}).json()["answer"]["tech"] is True
    assert post(env, "marks", {"comic": True}).json()["answer"] == {"asked": False, "tech": True, "comic": True,
                                                                    "flashback": False}
    assert n_responses(env.st) == 4  # one row per item, however often it is posted


@pytest.mark.parametrize("payload,code", [
    ({"date": "2026-12-18", "key": "nope", "answer": {}}, 400),
    ({"date": "2026-12-18", "key": "quiz", "answer": {"answers": {"99": 1}}}, 400),
    ({"date": "2026-12-18", "key": "quiz", "answer": {"answers": {"0": 1}, "extra": 1}}, 400),
    ({"date": "2026-12-18", "key": "word", "answer": {"text": "   "}}, 400),
    ({"date": "2026-12-18", "key": "word", "answer": {"text": "x" * 401}}, 400),
    ({"date": "2026-12-18", "key": "interview", "answer": {"text": "x" * 4001}}, 400),
    ({"date": "2026-12-18", "key": "word", "answer": "text"}, 400),
    ({"date": "18-12-2026", "key": "word", "answer": {"text": "hi"}}, 400),
    ({"date": "2026-12-18", "key": "word", "answer": {"text": "hi"}, "more": 1}, 400),
    ({"date": "2031-01-01", "key": "quiz", "answer": {"answers": {"0": 1}}}, 404),
])
def test_response_validation(env, payload, code):
    assert env.post("/api/response", json=payload).status_code == code
    assert n_responses(env.st) == 0


def test_response_size_and_content_type_limits(env):
    big = json.dumps({"date": "2026-12-18", "key": "word", "answer": {"text": "x" * 20000}})
    assert env.post("/api/response", content=big, headers={"content-type": "application/json"}).status_code == 413
    assert env.post("/api/response", content="date=2026-12-18",
                    headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 415


def test_response_and_grading_rate_limits(env, monkeypatch):
    monkeypatch.setattr(appmod, "RESP_LIMIT", appmod.RateLimiter(((3, 600),)))
    codes = [post(env, "marks", {"tech": True}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    monkeypatch.setattr(appmod, "RESP_LIMIT", appmod.RateLimiter(((100, 600),)))
    monkeypatch.setattr(appmod, "GRADE_LIMIT", appmod.RateLimiter(((2, 600),)))
    w = scoring.load_ctx(env.st, DAY).ed.word_wall.word
    codes = [post(env, "word", {"text": f"Try {i}: the {w} was enough today."}).status_code for i in range(3)]
    assert codes == [200, 200, 429]


# ---------------------------------------------------------------- graders
def test_grader_retries_second_model_then_rules_fallback(env):
    g = Grader(bad=1)
    out = grading.grade_sentence("quorum", "minimum members", "We had a quorum today, so we voted.", transport=g)
    assert out.model == "deepseek-v4.1-flash" and out.data["result"] == "correct" and len(g.calls) == 2
    assert "rejected" in g.calls[1]["messages"][1]["content"]
    g2 = Grader(bad=9)
    out = grading.grade_interview("Why cache?", ["speed", "memory"], "Because it is faster " * 12, transport=g2)
    assert out.model == "rules" and out.data["score"] == 3 and len(g2.calls) == 2 and out.errors


def test_rules_grade_can_be_regraded(env, monkeypatch):
    w = scoring.load_ctx(env.st, DAY).ed.word_wall.word
    monkeypatch.setattr(llm, "_http_transport", Grader(bad=99))
    j = post(env, "word", {"text": f"Our {w} was reached in the meeting today."}).json()
    assert j["graded_by"] == "rules"
    monkeypatch.setattr(llm, "_http_transport", Grader())
    j = env.post("/api/grade", json={"date": DAY.isoformat(), "key": "word"}).json()
    assert j["graded_by"] == "glm-5.3-flash" and j["result"] == "correct" and n_responses(env.st) == 1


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


def test_transcribe_logs_cost_and_errors(env):
    tr = grading.transcribe(b"x" * 2000, "audio/webm", seconds=30, store=env.st,
                            transport=lambda a, ct: {"text": "hello", "duration": 60.0, "words": [], "_model": "whisper-1"})
    assert tr["text"] == "hello"
    row = env.st.one("SELECT model, cost_usd, ok FROM llm_calls WHERE purpose = 'stt'")
    per_min = float(grading.settings()["stt"]["usd_per_minute"])
    assert row["model"] == "whisper-1" and float(row["cost_usd"]) == pytest.approx(per_min) and row["ok"]

    def boom(a, ct):
        raise grading.STTError("HTTP 500")
    with pytest.raises(grading.STTError):
        grading.transcribe(b"x" * 2000, "audio/webm", seconds=30, store=env.st, transport=boom)


def test_read_endpoint(env, monkeypatch):
    ed = scoring.load_ctx(env.st, DAY).ed
    text = ed.read_aloud.text
    spoken_words = text.split(" ")
    spoken_words[3] = "banana"
    monkeypatch.setattr(grading, "_openai_transport",
                        lambda a, ct: {"text": " ".join(spoken_words), "words": [], "duration": 40, "_model": "whisper-1"})
    r = env.post(f"/api/read?date={DAY}&seconds=40", content=b"\x1aE\xdf\xa3" + b"0" * 4000,
                 headers={"content-type": "audio/webm;codecs=opus"})
    j = r.json()
    assert r.status_code == 200 and 3 in j["feedback"]["stumble_idx"] and 0 < j["score"] <= 2
    assert n_responses(env.st) == 1
    assert "transcript" in json.loads(env.st.val("SELECT answer FROM responses"))
    assert env.post(f"/api/read?date={DAY}", content=b"0" * 4000, headers={"content-type": "text/plain"}).status_code == 415
    assert env.post(f"/api/read?date={DAY}", content=b"0" * 10, headers={"content-type": "audio/webm"}).status_code == 400
    monkeypatch.setattr(appmod, "STT_LIMIT", appmod.RateLimiter(((1, 600),)))
    h = {"content-type": "audio/webm"}
    assert env.post(f"/api/read?date={DAY}", content=b"0" * 4000, headers=h).status_code == 200
    assert env.post(f"/api/read?date={DAY}", content=b"0" * 4000, headers=h).status_code == 429


# ---------------------------------------------------------------- submit, streaks, badges, SR
def _complete(env, perfect=True):
    ed = scoring.load_ctx(env.st, DAY).ed
    w = ed.word_wall.word
    post(env, "word", {"text": f"Without a {w} the club could not vote at all."})
    post(env, "interview", {"text": "Keys and values are cached so each step reuses them. " * 3})
    post(env, "ws", {"found": scoring.placed_words(ed)})
    post(env, "quiz", {"answers": {str(i): (q.answer if perfect else ("zzz" if q.type == "blank" else (q.answer + 1) % len(q.options)))
                                   for i, q in enumerate(ed.puzzle.quiz)}})
    post(env, "spot", {"picks": {str(i): s.wrong for i, s in enumerate(ed.puzzle.spot_the_wrong_word)}})
    post(env, "marks", {k: True for k in scoring.MARKS})
    return ed


def test_submit_scores_updates_streak_badges_and_sr(env, tmp_path):
    st = env.st
    # yesterday was completed with a 2-day streak
    prev = st.insert("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-17', 99, '{}')")
    st.run("INSERT INTO streaks (day, edition_id, completed, score, max_score, current_streak, best_streak, user_id) "
           "VALUES ('2026-12-17', ?, 1, 15, 20, 2, 5, (SELECT id FROM users WHERE is_owner = 1))", (prev,))
    st.commit()
    ed = _complete(env)
    word = ed.word_wall.word
    before = st.one("SELECT stage, due_date FROM words WHERE LOWER(word) = ?", (word.lower(),))
    s = env.post("/api/submit", json={"date": DAY.isoformat()}).json()["summary"]
    assert s["stored"] and s["streak"] == 3 and s["best_streak"] == 5
    assert "🔥 3-day streak" in s["badges"] and "🧠 Quiz Whiz" in s["badges"] and "🔎 Word Detective" in s["badges"]
    assert "🎤 Arena Star" in s["badges"] and "✍️ Word Smith" in s["badges"]
    assert s["max"] == sum(scoring.max_points(ed).values()) and s["score"] == pytest.approx(s["max"] - 0.8 - 2.0)
    after = st.one("SELECT stage, due_date, last_result FROM words WHERE LOWER(word) = ?", (word.lower(),))
    assert after["last_result"] == "correct" and str(after["due_date"]) > str(before["due_date"] or "")
    reviews = st.val("SELECT COUNT(*) FROM word_reviews")
    row = st.one("SELECT completed, current_streak, score FROM streaks WHERE day = ?", (DAY.isoformat(),))
    assert row["completed"] == 1 and row["current_streak"] == 3
    # re-submit: score refreshed, spaced repetition not applied twice
    s2 = env.post("/api/submit", json={"date": DAY.isoformat()}).json()["summary"]
    assert s2["streak"] == 3 and st.val("SELECT COUNT(*) FROM word_reviews") == reviews
    assert st.val("SELECT COUNT(*) FROM streaks") == 2
    # masthead numbers for the next day
    state = env.get(f"/api/state?date={DAY}").json()
    assert state["streak"]["current"] == 3 and state["submitted"]["score"] == s2["score"]
    # commit-3 hook: numbers only, never the raw answers
    pub = (tmp_path / "summaries" / f"{DAY}.json").read_text()
    assert '"score"' in pub and "club could not vote" not in pub and "Keys and values" not in pub


def test_streak_resets_after_a_missed_day(env):
    prev = env.st.insert("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-17', 99, '{}')")
    env.st.run("INSERT INTO streaks (day, edition_id, completed, current_streak, best_streak, user_id) VALUES ('2026-12-17', ?, 0, 0, 4, (SELECT id FROM users WHERE is_owner = 1))",
               (prev,))
    env.st.commit()
    s = env.post("/api/submit", json={"date": DAY.isoformat()}).json()["summary"]
    assert s["streak"] == 1 and s["best_streak"] == 4 and s["pct"] == 0 and "🔥 3-day streak" not in s["badges"]


def test_missed_words_come_back_tomorrow(env):
    ed = _complete(env, perfect=False)
    env.post("/api/submit", json={"date": DAY.isoformat()})
    q = ed.puzzle.quiz[0]
    w = (q.answer if q.type == "blank" else q.options[q.answer]).lower()
    row = env.st.one("SELECT due_date, last_result FROM words WHERE LOWER(word) = ?", (w,))
    if row:  # quiz words that are in the bank: missed -> due the next day
        assert row["last_result"] == "missed" and str(row["due_date"]) == str(DAY + timedelta(days=1))


def test_badges_rules():
    mx = {"word": 2, "ws": 4, "quiz": 3, "read": 2, "interview": 4}
    b = scoring.badges_for({"ws": 4, "quiz": 3, "read": 1.5, "word": 2}, mx, {"interview": {"stars": 5}}, 7, 85)
    assert b == ["🔎 Word Detective", "🧠 Quiz Whiz", "🎙️ Brave Reader", "🎤 Arena Star", "✍️ Word Smith",
                 "🏆 Gold Star", "🔥 7-day streak"]
    assert scoring.badges_for({}, mx, {}, 2, 10) == []


def test_public_summary_has_numbers_only():
    s = {"date": "2026-12-18", "score": 10, "max": 20, "pct": 50, "badges": [], "text": "my secret answer",
         "transcript": "x", "feedback": "y"}
    assert scoring.public_summary(s) == {"date": "2026-12-18", "score": 10, "max": 20, "pct": 50, "badges": []}


def test_sample_edition_is_graded_but_not_stored(env):
    j = post(env, "quiz", {"answers": {"0": 0}}, day=date(2026, 12, 16)).json()
    assert j["stored"] is False and n_responses(env.st) == 0
    s = env.post("/api/submit", json={"date": "2026-12-16"}).json()["summary"]
    assert s["stored"] is False and s["streak"] is None
    assert env.get("/api/state?date=2026-12-16").json()["stored"] is False
