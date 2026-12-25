"""The reader's page: cards, answers, score, streak, revision, languages, categories, cleanup. No real model is called."""

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import AUTH
from fastapi.testclient import TestClient
from test_categories import Models

from readout import app as appmod
from readout import auth, cleanup, grading, llm, modelcall, reader, revision, tts, users
from readout.categories import evals, run
from readout.store import Store

DAY = date(2026, 12, 25)
A, B = "alice@example.com", "bob@example.org"


class Grader(Models):
    """Fake models: writes content and help like test_categories, and grades sentences."""
    sentence = "correct"

    def _reply(self, user, system):
        if "Target word:" in user:
            return "grade", {"result": self.sentence, "feedback": "Lovely use of the word.", "better": None}
        if "Candidate's answer" in user:
            return "grade", {"score": 4, "missed": ["caching"], "nice": "Clear."}
        return super()._reply(user, system)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Four categories for DAY in a SQLite DB, and a client signed in as the owner (script token)."""
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LOG_FILE", tmp_path / "llm.jsonl")
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path / "audio")
    monkeypatch.setattr(tts, "CACHE_DIR", tmp_path / "tts-cache")
    monkeypatch.setattr(modelcall, "BUSY_WAIT_S", 0)
    monkeypatch.setattr(reader, "clock", lambda: datetime(2027, 6, 1, tzinfo=timezone.utc))  # every test day has started
    monkeypatch.setattr(evals, "approved", lambda cat, models, lang=None: models)
    url = f"sqlite:///{tmp_path / 'r.sqlite3'}"
    st, models = Store.open(url), Grader()
    monkeypatch.setattr(llm, "_http_transport", models)
    run.generate(st, DAY, audio=False, spares=False)
    monkeypatch.setattr(appmod, "open_store", lambda: Store.open(url, migrate=False))
    for name in ("RESP_LIMIT", "GRADE_LIMIT", "STT_LIMIT", "AUTH_FAILS"):
        monkeypatch.setattr(appmod, name, appmod.RateLimiter(getattr(appmod, name).limits))
    c = TestClient(appmod.app, headers=AUTH)
    c.st, c.models = st, models
    yield c
    st.close()


def as_user(email):
    c = TestClient(appmod.app, base_url="https://testserver")
    c.cookies.set(auth.cookie_name(), auth.session_value(email))
    return c


def home(c, day=None):
    r = c.get("/api/home", params={"day": day.isoformat()} if day else {})
    assert r.status_code == 200, r.text
    return r.json()


def card(c, key, day=None):
    return next(x for x in home(c, day)["cards"] if x["key"] == key)


def answer(c, key, part, ans, day=None):
    return c.post("/api/answer", json={"id": card(c, key, day)["id"], "part": part, "answer": ans})


def vocab(env):
    return run.load(env.st, DAY, "vocabulary")[1].word


def sentence(c, word, day=None):
    r = answer(c, "vocabulary", "sentence", {"text": f"My friend said {word} twice today."}, day)
    assert r.status_code == 200, r.text
    return r.json()


def next_day(env, n=1):
    run.generate(env.st, DAY + timedelta(days=n), audio=False, spares=False)
    return DAY + timedelta(days=n)


# ---------------------------------------------------------------- the page
def test_page_has_the_readers_cards_and_hides_inner_text(env):
    j = home(env)
    assert [c["key"] for c in j["cards"]] == ["vocabulary", "story", "puzzles", "comic"]
    assert j["day"] == j["today"] == DAY.isoformat() and j["score"]["score"] == 0 and j["score"]["max"] == 30
    assert "speak" not in card(env, "story")["content"] and "plan" not in card(env, "comic")["content"]
    assert "sentence_a" not in json.dumps(card(env, "puzzles")["content"])
    assert card(env, "puzzles")["content"]["grid"] and card(env, "vocabulary")["media"]["say"]["word"]
    assert card(env, "vocabulary")["help"] is None and j["user"]["help_lang"] is None
    assert env.get("/api/home?day=2001-01-01").status_code == 404 and env.get("/api/home?day=x").status_code == 400


def test_page_works_before_any_content(env):
    env.st.run("DELETE FROM daily_content")
    env.st.commit()
    j = home(env)
    assert j["day"] is None and j["cards"] == [] and j["streak"] == {"current": 0, "today": False, "best": 0}


def test_sign_in_needed():
    c = TestClient(appmod.app, follow_redirects=False)
    assert c.get("/api/home").status_code == 401 and c.get("/media/2026-12-25/story/clip-0123456789ab.mp3").status_code == 302


def test_media_only_known_names(env):
    d = tts.AUDIO_DIR / DAY.isoformat() / "story"
    d.mkdir(parents=True)
    (d / "clip-0123456789ab.mp3").write_bytes(b"ID3xxx")
    (d / "manifest.json").write_text("{}")
    base = f"/media/{DAY}"
    assert env.get(f"{base}/story/clip-0123456789ab.mp3").content == b"ID3xxx"
    for bad in ("story/clip-ffffffffffff.mp3", "story/manifest.json", "nope/clip-0123456789ab.mp3", "story/..%2F..%2Fx"):
        assert env.get(f"{base}/{bad}").status_code == 404, bad
    assert env.get("/media/xx/story/clip-0123456789ab.mp3").status_code == 404


# ---------------------------------------------------------------- answers and score
def test_sentence_is_graded_once_and_the_better_try_counts(env):
    w = vocab(env)
    j = sentence(env, w)
    assert j["score"] == j["max"] == 10 and j["result"] == "correct" and j["streak"]["today"]
    n = len(env.models.calls)
    sentence(env, w)
    assert len(env.models.calls) == n  # the same sentence again: no new model call
    env.models.sentence = "close"
    j = answer(env, "vocabulary", "sentence", {"text": f"Another {w} sentence, a bit worse."}).json()
    assert j["score"] == 5 and j["best"] == 10 and j["day_score"]["score"] == 10
    assert card(env, "vocabulary")["answers"]["sentence"]["score"] == 10
    assert env.st.val("SELECT COUNT(*) FROM content_answers") == 1


def test_sentence_without_the_word_costs_nothing(env):
    n = len(env.models.calls)
    j = answer(env, "vocabulary", "sentence", {"text": "I went to the market today."}).json()
    assert j["result"] == "missed" and j["score"] == 0 and len(env.models.calls) == n


def test_puzzles_are_marked_by_code_and_the_first_pick_counts(env):
    c = card(env, "puzzles")["content"]
    q0 = c["quiz"][0]
    assert answer(env, "puzzles", "quiz", {"picks": {"0": q0["answer"]}}).json()["score"] == 1
    wrong = (q0["answer"] + 1) % len(q0["options"])
    assert answer(env, "puzzles", "quiz", {"picks": {"0": wrong}}).json()["score"] == 1
    assert answer(env, "puzzles", "quiz", {"picks": {"1": c["quiz"][1]["answer"].upper()}}).json()["score"] == 2
    answer(env, "puzzles", "ws", {"found": [c["words"][0], "NOTAWORD"]})
    j = answer(env, "puzzles", "ws", {"found": [w.lower() for w in c["words"][1:]]}).json()
    assert j["answer"]["found"] == c["words"] and j["score"] == 4
    spot = {str(i): s["wrong"] for i, s in enumerate(c["spot_the_wrong_word"])}
    assert answer(env, "puzzles", "spot", {"picks": spot}).json()["score"] == 3
    assert home(env)["score"]["categories"]["puzzles"] == [9, 10]


@pytest.mark.parametrize("key,part,ans", [
    ("puzzles", "quiz", {"picks": {"99": 1}}), ("puzzles", "quiz", {"picks": [1]}), ("puzzles", "ws", {"found": "x"}),
    ("puzzles", "quiz", {"picks": {"0": {"a": 1}}}), ("vocabulary", "sentence", {"text": "  "}),
    ("vocabulary", "sentence", {"text": "word " * 100}), ("vocabulary", "sentence", "text"), ("story", "read", {})])
def test_bad_answers_are_refused(env, key, part, ans):
    assert answer(env, key, part, ans).status_code == 400
    assert env.st.val("SELECT COUNT(*) FROM content_answers") == 0


def test_bad_requests_are_refused(env, monkeypatch):
    assert env.post("/api/answer", json={"id": 9999, "part": "quiz", "answer": {}}).status_code == 404
    assert env.post("/api/answer", json={"id": "x", "part": "quiz"}).status_code == 400
    assert answer(env, "comic", "read it", {}).status_code == 404
    assert env.post("/api/answer", json={"x": "x" * 20000}).status_code == 413
    assert env.post("/api/answer", content="id=1", headers={"content-type": "text/plain"}).status_code == 415
    monkeypatch.setattr(appmod, "GRADE_LIMIT", appmod.RateLimiter(((1, 600),)))
    sentence(env, vocab(env))
    assert answer(env, "vocabulary", "sentence", {"text": f"One more {vocab(env)} here."}).status_code == 429


def test_reading_aloud(env, monkeypatch):
    c = card(env, "story")
    said = c["content"]["text"].split(" ")
    said[3] = "banana"
    monkeypatch.setattr(grading, "_openai_transport",
                        lambda a, ct: {"text": " ".join(said), "words": [], "duration": 40, "_model": "whisper-1"})
    url, h = f"/api/read?id={c['id']}&seconds=40", {"content-type": "audio/webm;codecs=opus"}
    j = env.post(url, content=b"0" * 4000, headers=h).json()
    assert 3 in j["feedback"]["stumble_idx"] and 9 <= j["score"] < 10 and j["streak"]["current"] == 1
    assert env.post(url, content=b"0" * 4000, headers={"content-type": "text/plain"}).status_code == 415
    assert env.post(url, content=b"0" * 10, headers=h).status_code == 400

    def broken(a, ct):
        raise grading.STTError("HTTP 500")
    monkeypatch.setattr(grading, "_openai_transport", broken)
    assert env.post(url, content=b"1" * 4000, headers=h).status_code == 502
    assert card(env, "story")["answers"]["read"]["score"] == j["score"]


def test_answers_are_private(env):
    a, b = as_user(A), as_user(B)
    sentence(a, vocab(env))
    assert home(a)["score"]["score"] == 10 and home(b)["score"]["score"] == 0 and home(env)["score"]["score"] == 0
    assert home(b)["streak"]["current"] == 0 and home(b)["revision"]["total"] == 0


# ---------------------------------------------------------------- streak
def test_streak_needs_one_activity_a_day(env):
    w = vocab(env)
    assert home(env)["streak"] == {"current": 0, "today": False, "best": 0}
    answer(env, "puzzles", "quiz", {"picks": {"0": 99}})  # even a wrong answer is an activity
    assert home(env)["streak"] == {"current": 1, "today": True, "best": 1}
    next_day(env)
    assert home(env)["streak"] == {"current": 1, "today": False, "best": 1}  # still alive, not counted yet
    j = sentence(env, w, day=DAY)  # yesterday's card: its score goes to yesterday, the activity to today
    assert j["streak"] == {"current": 2, "today": True, "best": 2}
    assert home(env, DAY)["score"]["score"] == 10 and home(env)["score"]["score"] == 0
    next_day(env, 2)
    next_day(env, 3)
    assert home(env)["streak"] == {"current": 0, "today": False, "best": 2}
    answer(env, "puzzles", "quiz", {"picks": {"0": 0}})
    assert home(env)["streak"] == {"current": 1, "today": True, "best": 2}


def test_a_night_without_content_breaks_no_streak(env):
    sentence(env, vocab(env))
    next_day(env, 3)
    answer(env, "puzzles", "quiz", {"picks": {"0": 0}})
    assert home(env)["streak"]["current"] == 2


def test_streak_continues_from_the_old_editions(env):
    y = DAY - timedelta(days=1)
    env.st.run("INSERT INTO editions (edition_date, edition_no, content) VALUES (?, 8, '{}')", (y.isoformat(),))
    env.st.run("INSERT INTO streaks (user_id, day, completed, current_streak, best_streak) VALUES (?, ?, 1, 4, 6)",
               (users.owner_id(env.st), y.isoformat()))
    env.st.commit()
    assert home(env)["streak"] == {"current": 4, "today": False, "best": 6}
    assert sentence(env, vocab(env))["streak"] == {"current": 5, "today": True, "best": 6}


# ---------------------------------------------------------------- revision
def test_a_word_joins_the_list_once_answered_and_comes_back(env):
    w = vocab(env)
    env.models.sentence = "close"
    sentence(env, w)
    row = env.st.one("SELECT * FROM revision")
    assert row["word"] == w and str(row["due_date"]) == str(DAY + timedelta(days=3))
    env.models.sentence = "correct"
    answer(env, "vocabulary", "sentence", {"text": f"A better {w} sentence now."})
    assert str(env.st.val("SELECT due_date FROM revision")) == str(DAY + timedelta(days=7))
    assert home(env)["revision"] == {"cards": [], "waiting": 0, "total": 1}
    next_day(env, 7)
    env.st.run("DELETE FROM daily_content WHERE day = ?", (DAY.isoformat(),))  # the content is gone, the word is not
    env.st.commit()
    c = home(env)["revision"]["cards"][0]
    assert w not in json.dumps(c) and "____" in c["sentence"] and c["first"] == w[0] and c["letters"] == len(w)
    r = env.post("/api/revise", json={"id": c["id"], "text": w.upper() + " "}).json()
    assert r["result"] == "correct" and r["days"] == 14 and r["word"] == w and r["streak"]["today"]
    assert home(env)["score"]["score"] == 0  # revision counts for the streak, not the score
    assert env.post("/api/revise", json={"id": c["id"], "text": w}).status_code == 409


def test_revision_shows_five_a_day_and_only_to_its_owner(env):
    uid = users.owner_id(env.st)
    for i in range(8):
        revision.enroll(env.st, uid, DAY - timedelta(days=9), word=f"word{chr(97 + i) * 3}", meaning="m", examples=["x"],
                        help_meaning=None, result="missed")
    env.st.commit()
    r = home(env)["revision"]
    assert len(r["cards"]) == 5 and r["waiting"] == 3 and r["cards"][0]["sentence"] is None
    assert as_user(B).post("/api/revise", json={"id": r["cards"][0]["id"], "text": "x"}).status_code == 409
    for c in r["cards"]:
        assert env.post("/api/revise", json={"id": c["id"], "text": "no idea"}).json()["result"] == "missed"
    assert home(env)["revision"]["cards"] == [] and home(env)["revision"]["waiting"] == 3
    left = env.st.val("SELECT id FROM revision WHERE last_seen IS NULL")
    assert env.post("/api/revise", json={"id": left, "text": "x"}).status_code == 409


def test_a_missed_word_comes_back_before_the_waiting_ones(env):
    uid = users.owner_id(env.st)
    for i in range(8):
        revision.enroll(env.st, uid, DAY - timedelta(days=9), word=f"word{chr(97 + i) * 3}", meaning="m", examples=["x"],
                        help_meaning=None, result="missed")
    env.st.commit()
    first = home(env)["revision"]["cards"][0]["id"]
    env.post("/api/revise", json={"id": first, "text": "no idea"})
    next_day(env)
    assert home(env)["revision"]["cards"][0]["id"] == first


def test_revision_rules():
    assert [revision.next_review(s, "correct") for s in range(4)] == [(1, 7), (2, 14), (3, 30), (3, 30)]
    assert revision.next_review(2, "missed") == (0, 1) and revision.next_review(2, "close") == (2, 3)
    assert [revision.judge("reluctant", x) for x in ("Reluctant!", "relutant", "happy", "")] == ["correct", "close", "missed", "missed"]


def test_word_bank_moves_into_its_owners_list(tmp_path):
    from readout import db

    conn = db.connect(f"sqlite:///{tmp_path / 'old.sqlite3'}")
    db.migrate(conn, "sqlite")
    cur = conn.cursor()
    cur.execute("DROP TABLE revision")
    cur.execute("ALTER TABLE content_answers DROP COLUMN result")
    cur.execute("DELETE FROM schema_migrations WHERE version = '0008_revision'")
    cur.execute("INSERT INTO users (id, email) VALUES (1, 'o@example.com')")
    cur.execute("INSERT INTO words (word, kind, meaning, example, stage, due_date, user_id) VALUES "
                "('candid', 'english', 'open and honest', 'Be candid.', 2, '2026-12-30', 1), ('RAG', 'tech', 'x', '', 0, NULL, 1), "
                "('blank', 'english', NULL, '', 0, NULL, 1)")
    conn.commit()
    assert "0008_revision" in db.migrate(conn, "sqlite")
    rows = [tuple(r) for r in cur.execute("SELECT user_id, word, example, stage, due_date FROM revision")]
    assert rows == [(1, "candid", "Be candid.", 2, "2026-12-30")]


# ---------------------------------------------------------------- language and categories
def test_choosing_a_language_makes_todays_help_once(env):
    a, b = as_user(A), as_user(B)
    assert home(a)["user"]["help_lang"] is None
    n = len(env.models.calls)
    r = a.patch("/api/me", json={"help_lang": "thai"})
    assert r.status_code == 200 and r.json()["user"]["help_lang"] == "thai"
    assert card(a, "vocabulary")["help"]["meaning"] and card(a, "comic")["help"]["joke"] and card(b, "vocabulary")["help"] is None
    n2 = len(env.models.calls)
    assert n2 > n
    b.patch("/api/me", json={"help_lang": "thai"})
    assert len(env.models.calls) == n2 and card(b, "story")["help"]["gist"]  # already there
    a.patch("/api/me", json={"help_lang": "none"})
    assert card(a, "vocabulary")["help"] is None
    assert a.patch("/api/me", json={"help_lang": "klingon"}).status_code == 400
    sentence(b, vocab(env))
    assert env.st.val("SELECT help_meaning FROM revision")  # the list keeps the reader's own help


def test_categories_keep_one_that_scores(env):
    a = as_user(A)
    sentence(a, vocab(env))
    assert a.patch("/api/me", json={"categories": ["comic"]}).status_code == 400
    assert a.patch("/api/me", json={"categories": []}).status_code == 400
    assert a.patch("/api/me", json={"categories": ["nope", "story"]}).status_code == 400
    r = a.patch("/api/me", json={"categories": ["vocabulary", "comic"]}).json()
    assert [c["key"] for c in r["categories"] if c["on"]] == ["vocabulary", "comic"]
    j = home(a)
    assert [c["key"] for c in j["cards"]] == ["vocabulary", "comic"] and j["score"]["max"] == 10
    assert env.st.val("SELECT max_score FROM streaks") == 10  # today follows
    a.patch("/api/me", json={"categories": ["vocabulary", "story", "puzzles", "comic"]})
    assert env.st.val("SELECT COUNT(*) FROM user_categories") == 0  # the default set again


def test_changing_categories_never_alters_a_past_score(env):
    sentence(env, vocab(env))
    next_day(env)
    env.patch("/api/me", json={"categories": ["story"]})
    row = env.st.one("SELECT score, max_score FROM streaks WHERE day = ?", (DAY.isoformat(),))
    assert (row["score"], row["max_score"]) == (10, 30) and home(env, DAY)["score"]["max"] == 30
    assert home(env)["score"]["max"] == 10


# ---------------------------------------------------------------- 14-day cleanup
def test_cleanup_keeps_14_days_and_everything_personal(env, tmp_path):
    st = env.st
    sentence(env, vocab(env))
    old = (DAY - timedelta(days=5)).isoformat()
    st.run("INSERT INTO editions (edition_date, edition_no, content) VALUES (?, 3, ?)",
           (old, json.dumps({"tech_word": {"term": "RAG"}, "interview": {"topic": "caching"}, "flashback": {"paper": "P"}})))
    st.commit()
    for d in (DAY.isoformat(), "2027-01-07", "ondemand"):
        (tts.AUDIO_DIR / d).mkdir(parents=True, exist_ok=True)
    newest = next_day(env, 14)  # still the 13th day back for a reader where the newest has not started
    cleanup.run(st, newest)
    assert run.load(st, DAY, "story") and (tts.AUDIO_DIR / DAY.isoformat()).is_dir()
    assert st.val("SELECT COUNT(*) FROM editions") == 0
    assert {r["topic"] for r in st.all("SELECT topic FROM content_history WHERE day = ?", (old,))} == {"RAG", "caching", "P"}
    newest = next_day(env, 15)
    cleanup.run(st, newest + timedelta(days=60))  # counted from the newest content, not from today
    assert run.load(st, DAY, "story") is None and run.load(st, newest, "story")
    assert not (tts.AUDIO_DIR / DAY.isoformat()).exists() and (tts.AUDIO_DIR / "ondemand").is_dir()
    assert st.val("SELECT COUNT(*) FROM content_answers") == 0 and st.val("SELECT COUNT(*) FROM revision") == 1
    assert st.val("SELECT score FROM streaks WHERE day = ?", (DAY.isoformat(),)) == 10
    assert len(reader.page(st, users.by_id(st, users.owner_id(st)))["days"]) == 2


# ---------------------------------------------------------------- a day starts at midnight where the reader is
def test_a_day_opens_at_the_readers_own_midnight(env, monkeypatch):
    nxt = next_day(env, 1)  # the 26th, made before it starts in Japan
    monkeypatch.setattr(reader, "clock", lambda: datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc))

    def seen(tz):
        env.cookies.clear()
        if tz:
            env.cookies.set("tz", tz)
        return env.get("/api/home").json()

    assert seen("Asia/Tokyo")["today"] == seen("Asia%2FTokyo")["today"] == nxt.isoformat()
    for tz in ("Asia/Kolkata", "America/Los_Angeles", None, "Not/AZone", "../../etc/passwd"):
        h = seen(tz)
        assert h["today"] == h["local"] == DAY.isoformat() and [d["day"] for d in h["days"]] == [DAY.isoformat()]
    # tomorrow is closed in every way
    assert env.get(f"/api/home?day={nxt}").status_code == 404
    cid = env.st.val("SELECT id FROM daily_content WHERE day = ? AND category = 'puzzles'", (nxt.isoformat(),))
    assert env.post("/api/answer", json={"id": cid, "part": "quiz", "answer": {"picks": {"0": 0}}}).status_code == 404
    # today's answer counts for today, not for the newest day
    pid = env.st.val("SELECT id FROM daily_content WHERE day = ? AND category = 'puzzles'", (DAY.isoformat(),))
    r = env.post("/api/answer", json={"id": pid, "part": "quiz", "answer": {"picks": {"0": 0}}}).json()
    assert r["streak"]["current"] == 1 and [str(x["day"]) for x in env.st.all("SELECT day FROM streaks")] == [DAY.isoformat()]
    assert seen("Asia/Tokyo")["streak"] == {"current": 1, "today": False, "best": 1}
