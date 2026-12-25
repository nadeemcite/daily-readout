"""Phase 2: multi-user. Each user's answers, streaks and profile are their own; owner-only features stay owner-only."""

import pytest
from fastapi.testclient import TestClient

from conftest import AUTH
from readout import app as appmod, auth, users
from readout.store import Store
from test_home import env, vocab, answer  # noqa: F401 - shared fixture (four categories in a SQLite DB)

A, B = "alice@example.com", "bob.builder@example.org"


def as_user(email):
    c = TestClient(appmod.app, base_url="https://testserver")
    c.cookies.set(auth.cookie_name(), auth.session_value(email))
    return c


def test_profile_create_edit_and_validate(env):  # noqa: F811
    b = as_user(B)
    me = b.get("/api/me").json()
    assert me["user"]["email"] == B and me["user"]["username"] == "bob_builder" and not me["user"]["is_owner"]
    assert me["caps"]["read"] == 3 and me["user"]["help_lang"] is None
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
    assert own["user"]["is_owner"] and own["caps"] == {}


def test_daily_caps_for_non_owners(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(users, "caps", lambda: {"grade": 1, "read": 1, "speak": 1})
    b, w = as_user(B), vocab(env)
    assert answer(b, "vocabulary", "sentence", {"text": f"A first fine {w} for the grader."}).status_code == 200
    r = answer(b, "vocabulary", "sentence", {"text": f"A second different {w} for the grader."})
    assert r.status_code == 429 and "daily limit" in r.json()["error"]
    for i in range(3):  # the owner is never capped
        assert answer(env, "vocabulary", "sentence", {"text": f"Owner {w} number {i} for the grader."}).status_code == 200
    from readout import audio_server
    monkeypatch.setattr(audio_server, "speak", lambda text: b"ID3fake")
    assert b.post("/api/speak", json={"text": "hello there"}).status_code == 200
    assert b.post("/api/speak", json={"text": "hello again"}).status_code == 429
    assert b.get("/api/me").json()["usage"] == {"grade": 1, "speak": 1}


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
    TestClient(appmod.app, headers=AUTH).get("/api/home")
    assert env.st.val("SELECT COUNT(*) FROM users") == 1  # only the owner: no stray users from scripts
