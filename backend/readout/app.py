"""FastAPI app: the JSON API and Sign in with Google (the pages are the Next.js app in frontend/).

  GET   /api/home?day=   the reader's page: cards with content, help, audio and answers; score, streak, revision
  POST  /api/answer      {id, part, answer} -> marked, stored, new score and streak
  POST  /api/read        Read-aloud recording (raw audio body, ?id=&seconds=) -> stumbled words, score
  POST  /api/revise      {id, text} -> one revision word marked and rescheduled
  POST  /api/speak       text with no pre-built clip -> Phonon MP3 from the local audio server
  GET   /api/me          profile, usage, categories; PATCH changes name, help language, categories
  GET   /media/{day}/{category}/{file}   Phonon audio
Everything except /healthz, /assets/, /login and /auth/* needs a Google sign-in (auth.py)."""

from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict, deque
from datetime import date
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from . import ROOT, auth

NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
app = FastAPI(title="Daily Reader", docs_url=None, redoc_url=None)


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    resp = await call_next(request)
    ctype = resp.headers.get("content-type", "")
    if ctype.startswith("text/html") and resp.headers.get("Cache-Control") != "no-store":
        resp.headers["Cache-Control"] = "no-cache"  # always revalidate pages
    elif request.url.path.startswith("/assets/") and request.url.query.startswith("v="):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"  # URL changes when content does
    return resp


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


class RateLimiter:
    def __init__(self, limits: tuple[tuple[int, int], ...], clock: Callable[[], float] = time.monotonic):
        self.limits, self.clock = limits, clock
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        horizon = max(w for _, w in self.limits)
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > horizon:
                q.popleft()
            if any(sum(1 for t in q if now - t <= w) >= n for n, w in self.limits):
                return False
            q.append(now)
            return True

    def over(self, key: str) -> bool:
        """True if the next hit would be refused (does not record one)."""
        now = self.clock()
        with self.lock:
            q = self.hits.get(key) or ()
            return any(sum(1 for t in q if now - t <= w) >= n for n, w in self.limits)


def client_ip(request: Request) -> str:
    h = request.headers
    ip = h.get("cf-connecting-ip") or (h.get("x-forwarded-for") or "").split(",")[0].strip()
    return ip or (request.client.host if request.client else "unknown")


def _bad(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


MAX_JSON = 16 * 1024
RESP_LIMIT = RateLimiter(((120, 600), (1000, 86400)))  # any answer POST
GRADE_LIMIT = RateLimiter(((10, 600), (40, 86400)))  # model-graded answers
STT_LIMIT = RateLimiter(((5, 600), (20, 86400)))  # read-aloud uploads
MEDIA_NAME = re.compile(r"^(read-[0-9a-f]{10}|clip-[0-9a-f]{12})\.mp3$")


def open_store():
    """The app's DB connection (replaced in tests)."""
    from .store import Store

    return Store.open(migrate=False)


class ApiError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.msg, self.status = msg, status


async def _json_body(request: Request) -> dict[str, Any]:
    if int(request.headers.get("content-length") or 0) > MAX_JSON:
        raise ApiError("too large", 413)
    raw = await request.body()
    if len(raw) > MAX_JSON:
        raise ApiError("too large", 413)
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise ApiError("send JSON", 415)
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        raise ApiError("invalid JSON") from None
    if not isinstance(data, dict):
        raise ApiError("invalid body")
    return data


def _date(v: Any) -> date:
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        raise ApiError("date must be YYYY-MM-DD") from None


def resolve_user(st: Any, email: str | None) -> dict[str, Any]:
    """The signed-in user (created on first use); scripts with the edition token act as the owner."""
    from . import users

    if email:
        return users.by_email(st, email) or users.upsert_login(st, email)
    return users.by_id(st, users.owner_id(st))  # type: ignore[return-value]


def _as_user(email: str | None, fn: Callable[[Any, dict[str, Any]], Any]) -> Any:
    """Run fn(store, user) with a fresh DB connection (sync; call through run_in_threadpool)."""
    from . import grading, reader, users
    from .categories.base import AnswerError

    try:
        st = open_store()
    except Exception:  # noqa: BLE001 - never leak DB details
        raise ApiError("database unavailable", 503) from None
    try:
        return fn(st, resolve_user(st, email))
    except users.UserError as e:
        raise ApiError(e.msg, e.status) from None
    except reader.ReaderError as e:
        raise ApiError(str(e), e.status) from None
    except AnswerError as e:
        raise ApiError(str(e)) from None
    except grading.STTError:
        raise ApiError("could not listen to the recording right now", 502) from None
    finally:
        st.close()


def _local(request: Request) -> date:
    """The date where the reader is. The page puts the browser's timezone in a cookie; it is not stored here."""
    from urllib.parse import unquote

    from . import reader

    return reader.local_day(unquote(request.cookies.get("tz") or ""))  # the page server sends "/" as %2F


def _spend(st: Any) -> None:
    from . import users

    try:
        users.check_spend(st)
    except Exception:  # noqa: BLE001 - the alarm must never break an answer
        pass


def _int(v: Any) -> int:
    if type(v) is not int and not (isinstance(v, str) and v.isdigit()):
        raise ApiError("invalid id")
    return int(v)


def _api(fn):
    async def wrapper(request: Request) -> JSONResponse:
        try:
            return await fn(request)
        except ApiError as e:
            return _bad(e.msg, e.status)
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger("readout").exception("api error")
            return _bad("something went wrong", 500)
    wrapper.__name__ = fn.__name__
    return wrapper


@app.get("/api/home")
@_api
async def api_home(request: Request) -> JSONResponse:
    from . import reader

    q = request.query_params.get("day")
    day = _date(q) if q else None
    return JSONResponse(await run_in_threadpool(_as_user, signed_in(request), lambda st, u: reader.page(st, u, day, _local(request))),
                        headers=NO_STORE)


def _answer(request: Request, content_id: int, part: str, raw: Any, kind: str, limit: RateLimiter) -> dict[str, Any]:
    """Mark one answer; `charge` runs only if it needs a paid model call."""
    from . import reader, users

    def run(st: Any, u: dict[str, Any]) -> dict[str, Any]:
        paid = []

        def charge() -> None:
            if not limit.allow(client_ip(request)):
                raise ApiError("too many tries, please wait a little", 429)
            users.take(st, u, kind)
            paid.append(1)

        res = reader.answer(st, u, content_id, part, raw, charge, _local(request))
        if paid:
            _spend(st)
        return res
    return _as_user(signed_in(request), run)


@app.post("/api/answer")
@_api
async def api_answer(request: Request) -> JSONResponse:
    data = await _json_body(request)
    if not RESP_LIMIT.allow(client_ip(request)):
        raise ApiError("too many answers, slow down", 429)
    part = str(data.get("part") or "")
    if part == "read":
        raise ApiError("send the recording to /api/read")
    return JSONResponse({"ok": True, **await run_in_threadpool(_answer, request, _int(data.get("id")), part,
                                                               data.get("answer"), "grade", GRADE_LIMIT)})


@app.post("/api/read")
@_api
async def api_read(request: Request) -> JSONResponse:
    """Raw audio body (audio/webm, audio/mp4, audio/ogg ...); ?id=&seconds=. Audio is never stored."""
    from . import grading

    try:
        seconds = min(max(float(request.query_params.get("seconds") or 0), 0), 3600)
    except ValueError:
        raise ApiError("seconds must be a number") from None
    ctype = request.headers.get("content-type", "")
    if not ctype.startswith("audio/"):
        raise ApiError("send the recording as audio/*", 415)
    limit = int(float((grading.settings().get("stt") or {}).get("max_audio_mb", 8)) * 1024 * 1024)
    if int(request.headers.get("content-length") or 0) > limit:
        raise ApiError("recording too large", 413)
    audio = await request.body()
    if len(audio) > limit:
        raise ApiError("recording too large", 413)
    if len(audio) < 1000:
        raise ApiError("recording is empty")
    raw = {"audio": audio, "type": ctype, "seconds": seconds}
    return JSONResponse({"ok": True, **await run_in_threadpool(_answer, request, _int(request.query_params.get("id")),
                                                               "read", raw, "read", STT_LIMIT)})


@app.post("/api/revise")
@_api
async def api_revise(request: Request) -> JSONResponse:
    from . import reader

    data = await _json_body(request)
    if not RESP_LIMIT.allow(client_ip(request)):
        raise ApiError("too many answers, slow down", 429)
    word_id, text = _int(data.get("id")), str(data.get("text") or "")[:80]
    return JSONResponse({"ok": True, **await run_in_threadpool(
        _as_user, signed_in(request), lambda st, u: reader.revise(st, u, word_id, text, _local(request)))})


@app.post("/api/ask")
@_api
async def api_ask(request: Request) -> JSONResponse:
    """Curiosity Inbox: {text} adds a question for the next edition, {remove: id} takes one back."""
    from . import inbox

    data = await _json_body(request)
    if not RESP_LIMIT.allow(client_ip(request)):
        raise ApiError("too many requests, slow down", 429)
    remove = _int(data["remove"]) if "remove" in data else None

    def run(st: Any, u: dict[str, Any]) -> dict[str, Any]:
        try:
            inbox.remove(st, u["id"], remove) if remove is not None else inbox.add(st, u["id"], str(data.get("text") or ""))
        except inbox.InboxError as e:
            raise ApiError(str(e)) from None
        return {k: v for k, v in inbox.page(st, u, None).items() if k != "answer"}
    return JSONResponse({"ok": True, **await run_in_threadpool(_as_user, signed_in(request), run)})


@app.get("/media/{day}/{category}/{name}")
def media(day: str, category: str, name: str) -> Response:
    from .categories import CATEGORIES
    from .categories.run import audio_dir

    try:
        d = date.fromisoformat(day)
    except ValueError:
        return _bad("not found", 404)
    if category not in CATEGORIES or not MEDIA_NAME.match(name) or not (path := audio_dir(d, category) / name).is_file():
        return _bad("not found", 404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})


SPEAK_LIMIT = RateLimiter(((30, 600), (200, 86400)))  # on-demand Phonon (cache hits count too)


def _take_speak(email: str | None) -> None:
    from . import users

    try:
        st = open_store()
    except Exception:  # noqa: BLE001 - no DB: fall back to the per-IP limit only
        return
    try:
        users.take(st, resolve_user(st, email), "speak")
    except users.UserError as e:
        raise ApiError(e.msg, e.status) from None
    finally:
        st.close()


@app.post("/api/speak")
@_api
async def api_speak(request: Request) -> Response:
    """{text} -> audio/mpeg in the edition's Phonon voice, from the local audio server.
    Only for text with no pre-built clip; the page never uses another voice."""
    from . import audio_server

    data = await _json_body(request)
    if set(data) - {"text"}:
        raise ApiError("unexpected fields")
    text = str(data.get("text") or "")
    if not SPEAK_LIMIT.allow(client_ip(request)):
        raise ApiError("too many audio requests, try again later", 429)
    await run_in_threadpool(_take_speak, signed_in(request))
    try:
        audio = await run_in_threadpool(audio_server.speak, text)
    except audio_server.AudioServerError as e:
        raise ApiError(str(e), e.status) from None
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------- auth (Sign in with Google -> session cookie)
AUTH_FAILS = RateLimiter(((10, 600), (50, 86400)))  # bad script tokens / failed sign-ins per client


def _html(body: str, code: int = 200) -> HTMLResponse:
    return HTMLResponse(body, status_code=code, headers=NO_STORE)


def _to_login(request: Request) -> HTMLResponse | JSONResponse | RedirectResponse:
    path = request.url.path
    if path.startswith("/api/") or "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"ok": False, "error": "sign in required", "login": "/login"}, status_code=401,
                            headers=NO_STORE)
    if request.method in ("GET", "HEAD"):
        nxt = auth.safe_next(path + ("?" + request.url.query if request.url.query else ""))
        loc = "/login" + ("?" + urlencode({"next": nxt}) if nxt != "/" else "")
        return RedirectResponse(loc, status_code=302, headers=NO_STORE)
    return _html(auth.login_page(), 401)


def _same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        return origin is None
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return urlsplit(origin).netloc == host


def _set_cookie(resp: Any, name: str, value: str, max_age: int, path: str = "/") -> None:
    resp.set_cookie(name, value, max_age=max_age, httponly=True, secure=True, samesite="lax", path=path)


def signed_in(request: Request) -> str | None:
    return auth.session_email(request.cookies.get(auth.cookie_name()))


@app.middleware("http")
async def edition_auth(request: Request, call_next):
    path = request.url.path
    if request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/") and not _same_origin(request):
        return _bad("cross-site request refused", 403)
    if auth.is_public(path) or not auth.enforced():
        return await call_next(request)
    if signed_in(request):
        return await call_next(request)
    given = auth.header_token(request.headers)  # local scripts only; browsers sign in with Google
    if given:
        ip = client_ip(request)
        if AUTH_FAILS.over(ip):
            return JSONResponse({"ok": False, "error": "too many attempts"}, status_code=429)
        if auth.check_token(given):
            return await call_next(request)
        AUTH_FAILS.allow(ip)
    return _to_login(request)


@app.api_route("/login", methods=["GET", "HEAD"])
def login(request: Request, next: str | None = None, error: str | None = None):  # noqa: A002
    nxt = auth.safe_next(next)
    if signed_in(request):
        return RedirectResponse(nxt, status_code=302, headers=NO_STORE)
    msg = {"state": "That sign-in link expired or was not started here. Please try again.",
           "google": "Google sign-in did not finish. Please try again.",
           "config": "Google sign-in is not configured on the server yet."}.get(error or "")
    return _html(auth.login_page(nxt, msg))


@app.api_route("/auth/google", methods=["GET", "HEAD"])
def auth_google(next: str | None = None):  # noqa: A002
    started = auth.start(next)
    if started is None:
        return RedirectResponse("/login?error=config", status_code=302, headers=NO_STORE)
    url, state_cookie = started
    resp = RedirectResponse(url, status_code=302, headers=NO_STORE)
    _set_cookie(resp, auth.STATE_COOKIE, state_cookie, auth.STATE_TTL, path="/auth/google")
    return resp


def _login_user(info: dict[str, Any]) -> None:
    from . import users

    st = open_store()
    try:
        users.upsert_login(st, info["email"], info.get("name"), info.get("picture"))
    finally:
        st.close()


@app.api_route("/auth/google/callback", methods=["GET", "HEAD"])
async def auth_google_callback(request: Request, code: str | None = None, state: str | None = None,
                               error: str | None = None):
    ip = client_ip(request)
    if AUTH_FAILS.over(ip):
        return _html(auth.login_page(error="Too many attempts. Please wait a few minutes."), 429)
    nxt = auth.check_state(state, request.cookies.get(auth.STATE_COOKIE))
    if nxt is None:
        AUTH_FAILS.allow(ip)
        resp = RedirectResponse("/login?error=state", status_code=302, headers=NO_STORE)
    elif error or not code:
        resp = RedirectResponse("/login?error=google", status_code=302, headers=NO_STORE)
    else:
        try:
            info = await run_in_threadpool(auth.exchange, code)
        except auth.OAuthError:
            info = None
        if info is None:
            resp = RedirectResponse("/login?error=google", status_code=302, headers=NO_STORE)
        elif not auth.allowed(info):
            AUTH_FAILS.allow(ip)
            resp = _html(auth.denied_page(info.get("email") or None), 403)
            resp.delete_cookie(auth.cookie_name(), path="/", secure=True, httponly=True, samesite="lax")
        else:
            value = auth.session_value(info["email"])
            try:
                await run_in_threadpool(_login_user, info)
            except Exception:  # noqa: BLE001 - the user row is also created lazily on first API call
                import logging

                logging.getLogger("readout").warning("could not record sign-in for a user")
            if not value:
                resp = RedirectResponse("/login?error=config", status_code=302, headers=NO_STORE)
            else:
                resp = RedirectResponse(nxt, status_code=302, headers=NO_STORE)
                _set_cookie(resp, auth.cookie_name(), value, auth.cookie_max_age())
    resp.delete_cookie(auth.STATE_COOKIE, path="/auth/google", secure=True, httponly=True, samesite="lax")
    return resp


@app.api_route("/auth/logout", methods=["GET", "HEAD"])
def auth_logout():
    resp = RedirectResponse("/login", status_code=302, headers=NO_STORE)
    resp.delete_cookie(auth.cookie_name(), path="/", secure=True, httponly=True, samesite="lax")
    return resp


def _me(st: Any, u: dict[str, Any], patch: dict[str, Any] | None = None, local: date | None = None) -> dict[str, Any]:
    from . import reader, users
    from .categories import CATEGORIES, LANGS

    if patch is not None:
        u = users.update_profile(st, u["id"], patch)
        if "categories" in patch:
            reader.rescore_today(st, u["id"], local)
    on = reader.categories_of(st, u["id"])
    return {"ok": True, "user": u, "usage": users.usage_today(st, u["id"]), "caps": {} if u["is_owner"] else users.caps(),
            "langs": ["none", *LANGS],
            "categories": [{"key": k, "name": c.name, "scored": c.scored, "on": k in on} for k, c in CATEGORIES.items()]}


HELP_LOCK = threading.Lock()  # one at a time: two readers choosing Thai together need it once


def _help_now(email: str | None, local: date) -> None:
    """Today's help (and tomorrow's, if it is already made) in a language the reader just chose, so they don't wait for the next run."""
    from . import reader
    from .categories import run

    with HELP_LOCK:
        try:
            st = open_store()
            try:
                u, day, newest = resolve_user(st, email), reader.reading_day(st, local), reader.reading_day(st)
                for d in sorted({day, newest} - {None}) if u["help_lang"] not in (None, "none") else ():
                    run.help_now(st, d, u["help_lang"], reader.categories_of(st, u["id"]))
            finally:
                st.close()
        except Exception:  # noqa: BLE001 - the page works without help; the nightly job makes tomorrow's
            import logging

            logging.getLogger("readout").exception("help for a new language failed")


@app.get("/api/me")
@_api
async def api_me(request: Request) -> JSONResponse:
    return JSONResponse(await run_in_threadpool(_as_user, signed_in(request), _me), headers=NO_STORE)


@app.patch("/api/me")
@_api
async def api_me_update(request: Request) -> JSONResponse:
    data = await _json_body(request)
    me = signed_in(request)
    res = await run_in_threadpool(_as_user, me, lambda st, u: _me(st, u, data, _local(request)))
    later = BackgroundTask(_help_now, me, _local(request)) if {"help_lang", "categories"} & set(data) else None
    return JSONResponse(res, headers=NO_STORE, background=later)


# The sign-in page's CSS and fonts.
app.mount("/assets", StaticFiles(directory=ROOT / "static"), name="assets")
