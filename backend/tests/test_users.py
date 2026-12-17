"""Phase 2: multi-user. Each user's answers, streaks and profile are their own; owner-only features stay owner-only."""

import pytest
from fastapi.testclient import TestClient

from conftest import AUTH
from readout import app as appmod, auth, scoring, users
from readout.store import Store
from test_p3 import DAY, env  # noqa: F401 - shared fixture (generated edition + SQLite DB)

A, B = "alice@example.com", "bob.builder@example.org"


def as_user(email):
    c = TestClient(appmod.app, base_url="https://testserver")
    c.cookies.set(auth.cookie_name(), auth.session_value(email))
    return c


def answer(c, key, ans):
    return c.post("/api/response", json={"date": DAY.isoformat(), "key": key, "answer": ans})


def state(c):
    r = c.get(f"/api/state?date={DAY.isoformat()}")
    assert r.status_code == 200, r.text
    return r.json()


def test_answers_are_private_per_user(env):  # noqa: F811
    a, b = as_user(A), as_user(B)
    ed = scoring.load_ctx(env.st, DAY).ed
    qs = ed.puzzle.quiz
    right = {str(i): q.answer for i, q in enumerate(qs)}
    assert answer(a, "quiz", {"answers": right}).status_code == 200
    assert state(a)["responses"]["quiz"]["score"] == 3
    assert "quiz" not in state(b)["responses"]          # B sees nothing of A's
    assert "quiz" not in state(env)["responses"]        # nor does the owner (script token)
    wrong = {"0": "zzz" if qs[0].type == "blank" else (qs[0].answer + 1) % len(qs[0].options)}
    assert answer(b, "quiz", {"answers": wrong}).status_code == 200
    assert state(a)["responses"]["quiz"]["score"] == 3   # B's answer did not overwrite A's
    assert state(b)["responses"]["quiz"]["score"] == 0
    st = env.st
    ua, ub = users.by_email(st, A), users.by_email(st, B)
    assert st.val("SELECT COUNT(*) FROM responses WHERE user_id = ?", (ua["id"],)) == 1
    assert st.val("SELECT COUNT(*) FROM responses WHERE user_id = ?", (ub["id"],)) == 1
    assert st.val("SELECT COUNT(*) FROM responses WHERE user_id IS NULL") == 0


def test_streaks_per_user_and_owner_only_side_effects(env, monkeypatch):  # noqa: F811
    hooked = []
    monkeypatch.setattr(scoring, "commit3_hook", lambda s: hooked.append(s))
    st = env.st
    reviews = st.val("SELECT COUNT(*) FROM word_reviews")
    a = as_user(A)
    answer(a, "marks", {k: True for k in scoring.MARKS})
    s = a.post("/api/submit", json={"date": DAY.isoformat()}).json()["summary"]
    assert s["streak"] == 1 and "words" not in s
    assert st.val("SELECT COUNT(*) FROM word_reviews") == reviews   # owner's Lafzi bank untouched
    assert hooked == []                                              # no public score commit for A
    assert state(a)["streak"]["current"] == 1
    assert state(as_user(B))["streak"]["current"] == 0               # B has no streak
    assert state(env)["streak"]["current"] == 0                      # owner neither
    s = env.post("/api/submit", json={"date": DAY.isoformat()}).json()["summary"]  # owner submits
    assert s["streak"] == 1 and len(hooked) == 1
    assert st.val("SELECT COUNT(*) FROM streaks WHERE day = ?", (DAY.isoformat(),)) == 2


def test_profile_create_edit_and_validate(env):  # noqa: F811
    b = as_user(B)
    me = b.get("/api/me").json()
    assert me["user"]["email"] == B and me["user"]["username"] == "bob_builder" and not me["user"]["is_owner"]
    assert me["features"] == {"wishes": False, "word_bank": False} and me["caps"]["read"] == 3
    r = b.patch("/api/me", json={"name": "  Bob   B ", "username": "@Bobby_1"})
    assert r.status_code == 200 and r.json()["user"]["name"] == "Bob B" and r.json()["user"]["username"] == "bobby_1"
    for bad in ("ab", "has space", "admin", "x" * 21):
        assert b.patch("/api/me", json={"username": bad}).status_code == 400, bad
    as_user(A).get("/api/me")
    assert as_user(A).patch("/api/me", json={"username": "bobby_1"}).status_code == 409
    assert b.patch("/api/me", json={"email": "x@y.z"}).status_code == 400
    assert b.patch("/api/me", json={"name": ""}).status_code == 400
    r = b.patch("/api/me", json={"name": "Evil"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    own = env.get("/api/me").json()
    assert own["user"]["is_owner"] and own["caps"] == {} and own["features"]["wishes"]


def test_daily_caps_for_non_owners(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(users, "caps", lambda: {"grade": 1, "read": 1, "speak": 1})
    b = as_user(B)
    assert answer(b, "word", {"text": "A first fine sentence for the grader."}).status_code == 200
    r = answer(b, "word", {"text": "A second different sentence for the grader."})
    assert r.status_code == 429 and "daily limit" in r.json()["error"]
    for i in range(3):  # the owner is never capped
        assert answer(env, "word", {"text": f"Owner sentence number {i} for the grader."}).status_code == 200
    from readout import audio_server
    monkeypatch.setattr(audio_server, "speak", lambda text: b"ID3fake")
    assert b.post("/api/speak", json={"text": "hello there"}).status_code == 200
    assert b.post("/api/speak", json={"text": "hello again"}).status_code == 429
    assert b.get("/api/me").json()["usage"] == {"grade": 1, "speak": 1}


def test_wishes_are_owner_only(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(appmod, "save_wish", lambda text, priority: 1)
    assert as_user(B).post("/api/wish", json={"text": "how do GPUs work"}).status_code == 403
    assert as_user(users.owner_email()).post("/api/wish", json={"text": "how do GPUs work"}).status_code == 201
    assert env.post("/api/wish", json={"text": "how do GPUs work"}).status_code == 201  # script token = owner


def test_edition_payload_has_no_owner_numbers(env):  # noqa: F811
    j = as_user(B).get(f"/api/editions/{DAY.isoformat()}").json()
    assert not {"streak", "best_streak", "yesterday"} & set(j["edition"]["masthead"])


def test_open_signup_and_login_upsert(tmp_path, monkeypatch):
    assert auth.allowed({"email": "stranger@example.net", "email_verified": True})
    assert not auth.allowed({"email": "stranger@example.net", "email_verified": False})
    assert auth.session_email(auth.session_value("stranger@example.net")) == "stranger@example.net"
    monkeypatch.setenv("READOUT_OPEN_SIGNUP", "0")
    assert not auth.allowed({"email": "stranger@example.net", "email_verified": True})
    st = Store.open(f"sqlite:///{tmp_path / 'u.sqlite3'}")
    u = users.upsert_login(st, "Stranger@Example.net", "Str Anger", "https://lh3.googleusercontent.com/a/x")
    assert u["email"] == "stranger@example.net" and u["name"] == "Str Anger" and u["username"] == "stranger"
    assert u["avatar"].startswith("https://") and not u["is_owner"]
    users.update_profile(st, u["id"], {"name": "Mine"})
    u2 = users.upsert_login(st, "stranger@example.net", "Google Name", "javascript:alert(1)")
    assert u2["name"] == "Mine" and u2["avatar"] == u["avatar"]  # their edit wins; bad avatar ignored
    assert users.upsert_login(st, "stranger2@example.net")["username"] == "stranger2"
    st.close()


def test_owner_backfill_moves_legacy_rows(tmp_path):
    from readout import db

    url = f"sqlite:///{tmp_path / 'legacy.sqlite3'}"
    conn = db.connect(url)
    cur = conn.cursor()
    cur.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
    conn.commit()
    for version, path in db.migration_files("sqlite"):  # the schema as it was before multi-user
        if version >= "0006":
            break
        for stmt in db._statements(db.render_sql(path.read_text(), "sqlite")):
            cur.execute(stmt)
        cur.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
    cur.execute("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-17', 2, '{}')")
    cur.execute("INSERT INTO items (edition_id, section, position, kind, payload) VALUES (1, 'puzzle', 1, 'quiz', '{}')")
    cur.execute("INSERT INTO responses (edition_id, item_id, answer, score) VALUES (1, 1, '{}', 3)")
    cur.execute("INSERT INTO streaks (day, edition_id, completed, current_streak, best_streak, summary) "
                "VALUES ('2026-12-17', 1, 1, 4, 9, '{\"x\": 1}')")
    conn.commit()
    conn.close()
    st = Store.open(url)  # migrates 0006 and moves legacy rows to the owner
    oid = users.owner_id(st)
    assert users.by_id(st, oid)["email"] == users.owner_email()
    assert st.val("SELECT user_id FROM responses") == oid
    row = st.one("SELECT * FROM streaks")
    assert row["user_id"] == oid and row["best_streak"] == 9 and row["summary"] == '{"x": 1}'
    st.close()


@pytest.mark.parametrize("email", [A])
def test_token_header_acts_as_owner(env, email):  # noqa: F811
    TestClient(appmod.app, headers=AUTH).get(f"/api/state?date={DAY.isoformat()}")
    assert env.st.val("SELECT COUNT(*) FROM users") == 1  # only the owner: no stray users from scripts
