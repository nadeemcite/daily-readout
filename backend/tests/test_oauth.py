"""Sign in with Google: OAuth flow, session cookie, next-URL safety, logout. Never calls Google or GSM."""

from __future__ import annotations

import json
import re
import time
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import TEST_CLIENT_ID, TEST_CLIENT_SECRET
from fastapi.testclient import TestClient

from readout import app as appmod
from readout import auth, todoist

ME = "nadeem.sajjad.1991@gmail.com"
CALLBACK = "https://read.devnadeem.com/auth/google/callback"


@pytest.fixture
def client():
    return TestClient(appmod.app, base_url="https://testserver", follow_redirects=False)


@pytest.fixture
def google(monkeypatch):
    """Fake token + userinfo endpoints. Set `google.info` to what Google would say about the account."""

    class G:
        info = {"email": ME, "email_verified": True}
        posts: list = []
        gets: list = []

    def post(url, form):
        G.posts.append((url, form))
        return {"access_token": "fake-access", "id_token": "x.y.z", "token_type": "Bearer"}

    def get(url, headers):
        G.gets.append((url, headers))
        return dict(G.info)

    G.posts, G.gets = [], []
    monkeypatch.setattr(auth, "_http_post", post)
    monkeypatch.setattr(auth, "_http_get", get)
    return G


def begin(c, nxt=None):
    r = c.get("/auth/google", params={"next": nxt} if nxt else None)
    assert r.status_code == 302
    return r, parse_qs(urlsplit(r.headers["location"]).query)["state"][0]


def set_cookies(r) -> list[str]:
    return r.headers.get_list("set-cookie")


def cookie_attrs(r, name) -> str:
    return next(h for h in set_cookies(r) if h.startswith(name + "="))


# ---------------------------------------------------------------- start
def test_login_page_is_public_and_themed(client):
    r = client.get("/login?next=/e/2026-12-17/")
    assert r.status_code == 200 and "Sign in with Google" in r.text and "Roz ka Akhbaar" in r.text
    assert 'href="/auth/google?next=%2Fe%2F2026-12-17%2F"' in r.text
    assert r.headers["cache-control"] == "no-store"
    assert client.head("/login").status_code == 200


def test_auth_google_redirects_with_state_cookie(client):
    r, state = begin(client, "/e/2026-12-17/")
    u = urlsplit(r.headers["location"])
    assert f"{u.scheme}://{u.netloc}{u.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    q = parse_qs(u.query)
    assert q["client_id"] == [TEST_CLIENT_ID] and q["redirect_uri"] == [CALLBACK]
    assert q["response_type"] == ["code"] and q["scope"] == ["openid email profile"]
    assert "redirect_uri=https%3A%2F%2Fread.devnadeem.com%2Fauth%2Fgoogle%2Fcallback" in r.headers["location"]
    assert TEST_CLIENT_SECRET not in r.headers["location"]
    sc = cookie_attrs(r, auth.STATE_COOKIE).lower()
    assert "httponly" in sc and "secure" in sc and "samesite=lax" in sc and "path=/auth/google" in sc
    assert "max-age=600" in sc and len(state) >= 24


def test_public_base_url_env_changes_callback(client, monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.test/")
    r, _ = begin(client)
    assert parse_qs(urlsplit(r.headers["location"]).query)["redirect_uri"] == ["https://example.test/auth/google/callback"]


# ---------------------------------------------------------------- callback
def test_state_mismatch_rejected(client, google):
    begin(client)
    r = client.get("/auth/google/callback", params={"code": "c0de", "state": "forged"})
    assert r.status_code == 302 and r.headers["location"] == "/login?error=state"
    assert google.posts == []  # no code exchange
    assert not any(h.startswith(auth.cookie_name() + "=") and "max-age=0" not in h.lower() for h in set_cookies(r))


def test_missing_state_cookie_rejected(google):
    c = TestClient(appmod.app, base_url="https://testserver", follow_redirects=False)
    r = c.get("/auth/google/callback", params={"code": "c0de", "state": "anything"})
    assert r.headers["location"] == "/login?error=state" and google.posts == []


def test_expired_state_rejected():
    v = auth.sign({"typ": "state", "state": "s", "next": "/", "exp": int(time.time()) - 1})
    assert auth.check_state("s", v) is None
    v = auth.sign({"typ": "state", "state": "s", "next": "/x", "exp": int(time.time()) + 60})
    assert auth.check_state("s", v) == "/x" and auth.check_state("t", v) is None


def test_allowlisted_verified_email_gets_session_cookie(client, google):
    _, state = begin(client, "/e/2026-12-17/?x=1")
    r = client.get("/auth/google/callback", params={"code": "c0de", "state": state})
    assert r.status_code == 302 and r.headers["location"] == "/e/2026-12-17/?x=1"
    url, form = google.posts[0]
    assert url == "https://oauth2.googleapis.com/token"
    assert form == {"code": "c0de", "client_id": TEST_CLIENT_ID, "client_secret": TEST_CLIENT_SECRET,
                    "redirect_uri": CALLBACK, "grant_type": "authorization_code"}
    assert google.gets[0] == ("https://openidconnect.googleapis.com/v1/userinfo", {"Authorization": "Bearer fake-access"})
    sc = cookie_attrs(r, auth.cookie_name())
    low = sc.lower()
    assert "httponly" in low and "secure" in low and "samesite=lax" in low and "path=/" in low
    assert f"max-age={180 * 86400}" in low
    value = sc.split(";")[0].split("=", 1)[1].strip('"')
    data = auth.unsign(value)
    assert data["email"] == ME and data["exp"] - data["iat"] == 180 * 86400
    assert auth.session_email(value) == ME
    assert TEST_CLIENT_SECRET not in sc and "fake-access" not in sc
    # the state cookie is cleared; the session now opens pages and the API
    assert any(h.startswith(auth.STATE_COOKIE + "=") and "max-age=0" in h.lower() for h in set_cookies(r))
    assert client.get("/api/state?date=2026-12-16").status_code == 200
    assert client.get("/login?next=/e/2026-12-16/").headers["location"] == "/e/2026-12-16/"


def test_email_case_insensitive_and_env_allowlist(client, google, monkeypatch):
    monkeypatch.setenv("READOUT_OPEN_SIGNUP", "0")  # allowlist mode is still supported
    google.info = {"email": "Nadeem.Sajjad.1991@Gmail.com", "email_verified": True}
    _, state = begin(client)
    r = client.get("/auth/google/callback", params={"code": "c", "state": state})
    assert r.status_code == 302 and r.headers["location"] == "/"
    monkeypatch.setenv("READOUT_ALLOWED_EMAILS", "someone@example.com, other@example.com")
    assert auth.allowed_emails() == {"someone@example.com", "other@example.com"}
    assert client.get("/api/state?date=2026-12-16").status_code == 401  # session re-checked against allowlist


@pytest.mark.parametrize("info", [
    {"email": ME, "email_verified": False},
    {"email": ME, "email_verified": "true"},      # must be strictly True
    {"email": ME},
    {"email": "intruder@example.com", "email_verified": True},
    {"email": "", "email_verified": True},
])
def test_unverified_or_not_allowlisted_gets_403(client, google, info, monkeypatch):
    monkeypatch.setenv("READOUT_OPEN_SIGNUP", "0")
    google.info = info
    _, state = begin(client)
    r = client.get("/auth/google/callback", params={"code": "c", "state": state})
    assert r.status_code == 403 and "Access is restricted" in r.text
    assert 'href="/auth/logout"' in r.text and "Try another account" in r.text
    assert not any(h.startswith(auth.cookie_name() + "=") and "max-age=0" not in h.lower() for h in set_cookies(r))
    assert client.get("/api/state?date=2026-12-16").status_code == 401


def test_google_error_or_failed_exchange(client, google, monkeypatch):
    _, state = begin(client)
    r = client.get("/auth/google/callback", params={"error": "access_denied", "state": state})
    assert r.headers["location"] == "/login?error=google" and google.posts == []

    def boom(url, form):
        raise ValueError("bad")

    monkeypatch.setattr(auth, "_http_post", boom)
    _, state = begin(client)
    r = client.get("/auth/google/callback", params={"code": "c", "state": state})
    assert r.headers["location"] == "/login?error=google"
    assert client.get("/login?error=google").status_code == 200


# ---------------------------------------------------------------- session cookie
def test_tampered_cookie_rejected(client):
    v = auth.session_value(ME)
    body, mac = v.split(".")
    forged = auth._b64(json.dumps({"typ": "session", "email": ME, "iat": 1, "exp": 4102444800}).encode())
    for bad in (f"{forged}.{mac}", f"{body}.{'0' * 64}", body, v + "x", "", "a.b.c"):
        client.cookies.set(auth.cookie_name(), bad)
        assert client.get("/api/state?date=2026-12-16").status_code == 401, bad
    other = auth.sign({"typ": "session", "email": ME, "iat": int(time.time()), "exp": int(time.time()) + 60},
                      key=b"some-other-key")
    assert auth.session_email(other) is None
    state_like = auth.sign({"typ": "state", "email": ME, "iat": int(time.time()), "exp": int(time.time()) + 60})
    assert auth.session_email(state_like) is None


def test_expired_cookie_rejected(client):
    old = auth.session_value(ME, now=time.time() - 181 * 86400)
    assert auth.session_email(old) is None
    client.cookies.set(auth.cookie_name(), old)
    r = client.get("/e/2026-12-16/")
    assert r.status_code == 302 and r.headers["location"].startswith("/login")
    fresh = auth.session_value(ME)
    assert auth.session_email(fresh, now=time.time() + 179 * 86400) == ME
    assert auth.session_email(fresh, now=time.time() + 181 * 86400) is None


def test_signed_in_reader_opens_every_edition_any_time(client):
    client.cookies.set(auth.cookie_name(), auth.session_value(ME))
    for path in ("/e/2026-12-16/", "/e/2026-12-20/", "/api/state?date=2026-12-16"):
        r = client.get(path)
        assert r.status_code not in (302, 401, 403), path


def test_session_key_fallbacks(monkeypatch):
    monkeypatch.delenv("READOUT_SESSION_SECRET")
    assert auth.session_key() == b"test-edition-token-not-real"  # edition token next
    monkeypatch.delenv("READOUT_EDITION_TOKEN")
    auth.clear_caches()
    import hashlib

    assert auth.session_key() == hashlib.sha256((TEST_CLIENT_SECRET + "readout-session-v1").encode()).digest()


# ---------------------------------------------------------------- next URL
@pytest.mark.parametrize("bad", [
    "//evil.example/x", "https://evil.example/", "http:/evil", "javascript:alert(1)", "/\\evil.example",
    "\\\\evil", "evil.example", "", None, "/auth/google", "/login?next=/x", "/ok\r\nSet-Cookie: x=1",
    "/" + "a" * 600,
])
def test_unsafe_next_rejected(bad):
    assert auth.safe_next(bad) == "/"


def test_unsafe_next_never_reaches_redirect(client, google):
    _, state = begin(client, "//evil.example/steal")
    r = client.get("/auth/google/callback", params={"code": "c", "state": state})
    assert r.status_code == 302 and r.headers["location"] == "/"
    assert client.get("/login?next=https://evil.example").headers["location"] == "/"


def test_safe_next_kept():
    assert auth.safe_next("/e/2026-12-17/?a=1#top") == "/e/2026-12-17/?a=1#top"


# ---------------------------------------------------------------- logout / gating
def test_logout_clears_cookie(client, google):
    _, state = begin(client)
    client.get("/auth/google/callback", params={"code": "c", "state": state})  # real sign-in sets the cookie
    assert client.get("/api/state?date=2026-12-16").status_code == 200
    r = client.get("/auth/logout")
    assert r.status_code == 302 and r.headers["location"] == "/login"
    sc = cookie_attrs(r, auth.cookie_name()).lower()
    assert "max-age=0" in sc or "expires=thu, 01 jan 1970" in sc
    assert client.get("/api/state?date=2026-12-16").status_code == 401


def test_unauthenticated_page_redirects_to_login(client):
    r = client.get("/e/2026-12-17/")
    assert r.status_code == 302 and r.headers["location"] == "/login?next=%2Fe%2F2026-12-17%2F"
    r = client.head("/e/2026-12-17/")
    assert r.status_code == 302 and r.headers["location"].startswith("/login")
    assert client.get("/").headers["location"] == "/login"


def test_api_returns_401_json(client):
    r = client.get("/api/state?date=2026-12-16")
    assert r.status_code == 401 and r.json() == {"ok": False, "error": "sign in required", "login": "/login"}
    assert client.post("/api/submit", json={}).status_code == 401


def test_public_paths_stay_public(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/assets/css/fonts.css").status_code == 200
    for p in ("/favicon.ico", "/robots.txt"):
        assert client.get(p).status_code in (200, 404)  # never a login redirect


# ---------------------------------------------------------------- Todoist
def test_todoist_link_has_no_token():
    day = date(2026, 12, 18)
    assert todoist.settings()["link_with_token"] is False
    dry = todoist.ensure_task(day, dry_run=True)
    assert dry["payload"]["description"] == "https://read.devnadeem.com/e/2026-12-18/"
    assert "?t=" not in json.dumps(dry)


def test_old_token_tasks_still_detected_as_duplicates():
    from test_p5 import FakeTodoist

    old = {"id": "77", "labels": ["reading"],
           "description": "https://read.devnadeem.com/e/2026-12-18/?t=old-token-not-real"}
    fake = FakeTodoist(existing=[old])
    r = todoist.ensure_task(date(2026, 12, 18), transport=fake)
    assert r["action"] == "exists" and r["task_id"] == "77"
    assert not [c for c in fake.calls if c[:2] == ("POST", "/tasks")]


def test_no_secret_in_rendered_pages():
    for html in (auth.login_page("/e/x/"), auth.denied_page("a@b.c")):
        assert TEST_CLIENT_SECRET not in html and TEST_CLIENT_ID not in html
        assert not re.search(r"\?t=", html)
