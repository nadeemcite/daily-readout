"""Sign-in with Google (OAuth 2.0 Authorization Code flow) + a signed session cookie.

  GET /login                 themed "Sign in with Google" page (200)
  GET /auth/google           -> accounts.google.com, with a CSRF `state` kept in a short-lived signed cookie
  GET /auth/google/callback  state check -> code exchange -> userinfo -> email_verified + allowlist
                             -> `readout_auth` session cookie (HMAC-SHA256, 180 days, expiry checked here)
  GET /auth/logout           clears the session -> /login

Secrets come from env first, then Secret Manager (secrets.py; config.yaml holds names only):
google_oauth_client_id / google_oauth_client_secret (env GOOGLE_OAUTH_CLIENT_ID / _SECRET). Cookie signing key:
env READOUT_SESSION_SECRET, else readout_edition_token, else sha256(client secret + "readout-session-v1").
No key -> nobody is signed in (fails closed). Values are never logged or printed.

The old `?t=` link login is gone: tokens never appear in URLs. Local scripts may still send the edition token
in an `X-Readout-Token` header; browsers never need it. There is no time lock: a signed-in reader can open
every edition, current or past, at any hour.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets as pysecrets
import time
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache
from html import escape
from typing import Any, Callable

from .config import load_config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CALLBACK_PATH = "/auth/google/callback"
DEFAULT_BASE = "https://read.devnadeem.com"
DEFAULT_ALLOWED = "nadeem.sajjad.1991@gmail.com"
STATE_COOKIE = "readout_oauth_state"
STATE_TTL = 600  # 10 minutes to finish signing in
SESSION_CONTEXT = b"readout-session-v1"


# ---------------------------------------------------------------- secrets (cached; never logged)
def _secret(key: str) -> str | None:
    from .secrets import get_secret

    try:
        v = get_secret(key, required=False)
    except Exception:  # noqa: BLE001 - GSM unreachable: behave as "not configured" (fails closed)
        return None
    return str(v) if v else None


@lru_cache(maxsize=1)
def edition_token() -> str | None:
    return _secret("edition_token")


@lru_cache(maxsize=1)
def client_id() -> str | None:
    return _secret("google_client_id")


@lru_cache(maxsize=1)
def client_secret() -> str | None:
    return _secret("google_client_secret")


def session_key() -> bytes | None:
    env = os.environ.get("READOUT_SESSION_SECRET")
    if env:
        return env.encode()
    tok = edition_token()
    if tok:
        return tok.encode()
    cs = client_secret()
    if cs:
        return hashlib.sha256((cs + "readout-session-v1").encode()).digest()
    return None


def clear_caches() -> None:
    for f in (edition_token, client_id, client_secret):
        f.cache_clear()


# ---------------------------------------------------------------- settings
def settings() -> dict[str, Any]:
    return load_config().get("auth") or {}


def enforced() -> bool:
    return bool(settings().get("enforce", True))


def cookie_name() -> str:
    return str(settings().get("cookie_name", "readout_auth"))


def cookie_max_age() -> int:
    return int(settings().get("cookie_days", 180)) * 86400


def base_url() -> str:
    return (os.environ.get("PUBLIC_BASE_URL") or settings().get("public_base_url") or DEFAULT_BASE).rstrip("/")


def callback_url() -> str:
    return base_url() + CALLBACK_PATH


def open_signup() -> bool:
    """Any verified Google account may sign in (restructure Phase 2). Off: only READOUT_ALLOWED_EMAILS."""
    v = os.environ.get("READOUT_OPEN_SIGNUP")
    if v is not None and v.strip() != "":
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(settings().get("open_signup", True))


def allowed_emails() -> set[str]:
    raw = os.environ.get("READOUT_ALLOWED_EMAILS") or DEFAULT_ALLOWED
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


# ---------------------------------------------------------------- edition token (scripts header, edition hash)
def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _eq(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode(), b.encode())


def check_token(given: str | None, expected: str | None = None) -> bool:
    return _eq(given, edition_token() if expected is None else expected)


def header_token(headers: Any) -> str | None:
    """Only the `X-Readout-Token` header (local scripts). The `?t=` query login no longer exists."""
    return headers.get("x-readout-token")


# ---------------------------------------------------------------- signed values
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(data: dict[str, Any], key: bytes | None = None) -> str | None:
    key = key if key is not None else session_key()
    if not key:
        return None
    body = _b64(json.dumps(data, separators=(",", ":"), sort_keys=True).encode())
    mac = hmac.new(key, SESSION_CONTEXT + b"." + body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{mac}"


def unsign(value: str | None, key: bytes | None = None) -> dict[str, Any] | None:
    key = key if key is not None else session_key()
    if not key or not value or value.count(".") != 1:
        return None
    body, mac = value.split(".")
    want = hmac.new(key, SESSION_CONTEXT + b"." + body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac.encode(), want.encode()):
        return None
    try:
        data = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def session_value(email: str, now: float | None = None) -> str | None:
    now = int(now if now is not None else time.time())
    return sign({"typ": "session", "email": email.lower(), "iat": now, "exp": now + cookie_max_age()})


def session_email(value: str | None, now: float | None = None) -> str | None:
    """The signed-in email, if the cookie is authentic, unexpired and (without open sign-up) still allowlisted."""
    d = unsign(value)
    if not d or d.get("typ") != "session":
        return None
    now = time.time() if now is None else now
    exp, iat, email = d.get("exp"), d.get("iat"), d.get("email")
    if not isinstance(exp, int) or not isinstance(iat, int) or not isinstance(email, str):
        return None
    if exp <= now or iat > now + 300 or exp - iat > cookie_max_age():
        return None
    return email if open_signup() or email.lower() in allowed_emails() else None


# ---------------------------------------------------------------- next URL
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def safe_next(n: str | None) -> str:
    """A same-site relative path, or "/". Rejects //host, schemes, backslashes and control chars."""
    if not n or not isinstance(n, str) or len(n) > 512:
        return "/"
    if not n.startswith("/") or n.startswith("//") or "\\" in n or _SCHEME.match(n):
        return "/"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in n):
        return "/"
    parts = urllib.parse.urlsplit(n)
    if parts.scheme or parts.netloc:
        return "/"
    if parts.path.startswith(("/auth/", "/login")):
        return "/"
    return n


# ---------------------------------------------------------------- OAuth flow
def start(next_url: str | None) -> tuple[str, str] | None:
    """(Google authorize URL, signed state cookie value), or None if not configured."""
    cid = client_id()
    if not cid or not session_key():
        return None
    state = pysecrets.token_urlsafe(24)
    cookie = sign({"typ": "state", "state": state, "next": safe_next(next_url), "exp": int(time.time()) + STATE_TTL})
    q = {"client_id": cid, "redirect_uri": callback_url(), "response_type": "code", "scope": "openid email profile",
         "state": state, "prompt": "select_account", "access_type": "online", "include_granted_scopes": "true"}
    return f"{AUTH_URL}?{urllib.parse.urlencode(q)}", cookie or ""


def check_state(given: str | None, cookie: str | None, now: float | None = None) -> str | None:
    """The saved next URL if `state` matches the signed cookie and has not expired, else None."""
    d = unsign(cookie)
    if not d or d.get("typ") != "state" or not given:
        return None
    if not isinstance(d.get("exp"), int) or d["exp"] <= (time.time() if now is None else now):
        return None
    if not _eq(str(d.get("state") or ""), given):
        return None
    return safe_next(d.get("next"))


Post = Callable[[str, dict[str, str]], dict[str, Any]]
Get = Callable[[str, dict[str, str]], dict[str, Any]]


def _http_post(url: str, form: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded",
                                          "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - fixed https URL
        return json.loads(r.read())


def _http_get(url: str, headers: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={**headers, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - fixed https URL
        return json.loads(r.read())


class OAuthError(Exception):
    """A failed sign-in. The message is safe to show (no codes, tokens or secrets)."""


def exchange(code: str, *, post: Post | None = None, get: Get | None = None) -> dict[str, Any]:
    """Code -> tokens -> OpenID userinfo. Returns {"email", "email_verified"}."""
    cid, cs = client_id(), client_secret()
    if not cid or not cs:
        raise OAuthError("Google sign-in is not configured")
    try:
        tok = (post or _http_post)(TOKEN_URL, {"code": code, "client_id": cid, "client_secret": cs,
                                               "redirect_uri": callback_url(), "grant_type": "authorization_code"})
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise OAuthError("Google did not accept the sign-in code") from None
    access = tok.get("access_token") if isinstance(tok, dict) else None
    if not access:
        raise OAuthError("Google did not accept the sign-in code")
    try:
        info = (get or _http_get)(USERINFO_URL, {"Authorization": f"Bearer {access}"})
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise OAuthError("could not read your Google profile") from None
    if not isinstance(info, dict):
        raise OAuthError("could not read your Google profile")
    pic = info.get("picture")
    return {"email": str(info.get("email") or ""), "email_verified": info.get("email_verified") is True,
            "name": str(info.get("name") or "")[:80] or None,
            "picture": pic if isinstance(pic, str) and pic.startswith("https://") else None}


def allowed(info: dict[str, Any]) -> bool:
    if info.get("email_verified") is not True or "@" not in str(info.get("email") or ""):
        return False
    return open_signup() or str(info.get("email") or "").lower() in allowed_emails()


# ---------------------------------------------------------------- public paths
PUBLIC_PREFIXES = ("/assets/",)
PUBLIC_PATHS = {"/healthz", "/favicon.ico", "/robots.txt", "/login", "/auth/google", CALLBACK_PATH, "/auth/logout"}


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


# ---------------------------------------------------------------- pages (warm newspaper look)
_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Roz ka Akhbaar · {title}</title><link rel="stylesheet" href="/assets/css/fonts.css">
<style>
:root{{--ink:#1d1b2f;--soft:#4a4763;--paper:#fff8e7;--paper2:#fff1cc;--sun:#ffd23f;--coral:#ff6b6b}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;
background:var(--paper) repeating-linear-gradient(0deg,transparent 0 27px,rgba(29,27,47,.04) 27px 28px);
color:var(--ink);font:17px/1.55 "Nunito",system-ui,sans-serif}}
main{{width:100%;max-width:30rem;background:#fffdf7;border:3px solid var(--ink);border-radius:20px;
box-shadow:6px 6px 0 var(--ink);padding:28px 28px 24px;text-align:center}}
.mast{{font:700 2.2rem/1.05 "Fredoka",system-ui,sans-serif;letter-spacing:.5px;margin:0}}
.rule{{border:0;border-top:2px dashed var(--ink);margin:12px 0 4px}}
.date{{font:1.05rem "Patrick Hand",cursive;color:var(--soft);margin:0 0 14px}}
h1{{font:600 1.35rem/1.25 "Fredoka",system-ui,sans-serif;margin:14px 0 6px}}p{{color:var(--soft);margin:.4rem 0}}
.btn{{display:inline-flex;align-items:center;gap:10px;margin:18px 0 6px;padding:11px 20px;background:var(--sun);
color:var(--ink);font:600 1.05rem "Fredoka",system-ui,sans-serif;text-decoration:none;border:3px solid var(--ink);
border-radius:14px;box-shadow:3px 3px 0 var(--ink)}}.btn:hover{{transform:translate(-1px,-1px);box-shadow:4px 4px 0 var(--ink)}}
.btn svg{{width:20px;height:20px;background:#fff;border-radius:50%;padding:2px}}
.small{{font-size:.9rem}}.small a{{color:var(--ink)}}.err{{color:#b3261e}}.stamp{{font-size:2.4rem}}
</style></head><body><main>
<p class="mast">Roz ka Akhbaar</p><hr class="rule"><p class="date">The Daily Readout · {tagline}</p>
{body}
</main></body></html>"""

_G = ('<svg viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9 3.5l6.7-6.7C35.6 '
      '2.4 30.2 0 24 0 14.6 0 6.6 5.4 2.7 13.3l7.8 6C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.1 '
      '24.6c0-1.6-.1-3.1-.4-4.6H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.4 5.7c4.3-4 6.9-9.9 6.9-17z"/><path '
      'fill="#FBBC05" d="M10.5 28.7c-.5-1.5-.8-3-.8-4.7s.3-3.2.8-4.7l-7.8-6C1 16.6 0 20.2 0 24s1 7.4 2.7 '
      '10.7l7.8-6z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.4-5.7c-2.1 1.4-4.8 2.3-8.5 '
      '2.3-6.3 0-11.6-4.1-13.5-9.8l-7.8 6C6.6 42.6 14.6 48 24 48z"/></svg>')


def login_page(next_url: str = "/", error: str | None = None) -> str:
    href = "/auth/google" + ("?" + urllib.parse.urlencode({"next": next_url}) if next_url != "/" else "")
    err = f'<p class="err">{escape(error)}</p>' if error else ""
    body = (f'<div class="stamp">🗞️</div><h1>Good evening! Your paper is waiting.</h1>'
            f"<p>Sign in with your Google account to read today's edition and every one before it.</p>{err}"
            f'<a class="btn" href="{escape(href)}">{_G}<span>Sign in with Google</span></a>'
            f'<p class="small">{escape(_who_can())}</p>')
    return _PAGE.format(title="sign in", body=body, tagline=_tagline())


def denied_page(email: str | None = None) -> str:
    who = f" (<b>{escape(email)}</b>)" if email else ""
    body = (f'<div class="stamp">🔒</div><h1>Access is restricted</h1>'
            f"<p>The Google account you used{who} can't open this paper: "
            + ("its email address is not verified with Google.</p>" if open_signup() else "it is not on the delivery list, or its email is not verified.</p>")
            + f'<a class="btn" href="/auth/logout">{_G}<span>Try another account</span></a>'
            f'<p class="small"><a href="/auth/logout">Sign out</a></p>')
    return _PAGE.format(title="access restricted", body=body, tagline=_tagline())


def _tagline() -> str:
    return "a fresh edition every day" if open_signup() else "delivered to one reader"


def _who_can() -> str:
    if open_signup():
        return "Any Google account works. Your answers, scores and streak are kept in your own space."
    return "Only the reader this paper is delivered to can open it."
