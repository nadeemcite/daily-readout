"""FastAPI app: the static site behind edition-link auth, plus the API.

  GET  /api/state     stored answers, grades, submit result, live streak (hydrates the page)
  POST /api/response  one section's answer -> validated, scored/graded, upserted (one per edition item)
  POST /api/grade     re-grade a stored text answer (after a rules fallback)
  POST /api/read      Read-Aloud recording (raw audio body) -> speech-to-text -> stumbled words
  POST /api/submit    "I'm done": total score, streak, badges, spaced repetition, commit-3 hook
  POST /api/wish      Curiosity Inbox (P2)
Everything except /healthz and /assets/ needs the edition token (auth.py)."""

from __future__ import annotations

import json
from datetime import date
from urllib.parse import urlencode, urlsplit
import threading
import time
from collections import defaultdict, deque
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from . import ROOT, auth
from .config import load_config

SITE = ROOT / load_config()["site"]["out_dir"]

app = FastAPI(title="Daily Readout", docs_url=None, redoc_url=None)


@app.middleware("http")
async def cache_headers(request: Request, call_next):
    resp = await call_next(request)
    ctype = resp.headers.get("content-type", "")
    if ctype.startswith("text/html"):
        resp.headers["Cache-Control"] = "no-cache"  # always revalidate pages
    elif request.url.path.startswith("/assets/") and request.url.query.startswith("v="):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"  # URL changes when content does
    return resp


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------- Curiosity Inbox: POST /api/wish
WISH_MIN, WISH_MAX = 3, 280
MAX_BODY = 4096
RATE_LIMITS = ((5, 600), (20, 86400))  # per client: 5 per 10 min, 20 per day


class RateLimiter:
    def __init__(self, limits: tuple[tuple[int, int], ...] = RATE_LIMITS, clock: Callable[[], float] = time.monotonic):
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


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    h = request.headers
    ip = h.get("cf-connecting-ip") or (h.get("x-forwarded-for") or "").split(",")[0].strip()
    return ip or (request.client.host if request.client else "unknown")


def save_wish(text: str, priority: str) -> int:
    """Insert a queued wish; returns the queue length. Replaced in tests."""
    from .store import Store

    st = Store.open(migrate=False)
    try:
        st.run("INSERT INTO wishes (text, source, priority) VALUES (?, 'edition', ?)", (text, priority))
        st.commit()
        return int(st.val("SELECT COUNT(*) FROM wishes WHERE status = 'queued'") or 0)
    finally:
        st.close()


def _bad(msg: str, code: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": msg}, status_code=code)


@app.post("/api/wish")
async def api_wish(request: Request) -> JSONResponse:
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        return _bad("too large", 413)
    raw = await request.body()
    if len(raw) > MAX_BODY:
        return _bad("too large", 413)
    data: Any
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            return _bad("invalid JSON")
    else:
        from urllib.parse import parse_qs

        data = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace")).items()}
    if not isinstance(data, dict):
        return _bad("invalid body")
    text = " ".join(str(data.get("text") or "").split())
    priority = str(data.get("priority") or "normal")
    if not WISH_MIN <= len(text) <= WISH_MAX:
        return _bad(f"wish must be {WISH_MIN}-{WISH_MAX} characters")
    if priority not in ("normal", "high"):
        return _bad("priority must be normal or high")
    if not limiter.allow(client_ip(request)):
        return _bad("too many wishes, try again later", 429)
    try:
        queued = save_wish(text, priority)
    except Exception:  # noqa: BLE001 - never leak DB details
        return _bad("could not save the wish right now", 503)
    return JSONResponse({"ok": True, "queued": queued}, status_code=201)


# ---------------------------------------------------------------- P3: responses, grading, read-aloud, submit
MAX_JSON = 16 * 1024
RESP_LIMIT = RateLimiter(((120, 600), (1000, 86400)))  # any answer POST
GRADE_LIMIT = RateLimiter(((10, 600), (40, 86400)))  # model-graded answers
STT_LIMIT = RateLimiter(((5, 600), (20, 86400)))  # read-aloud uploads
TEXT_KEYS = ("word", "interview")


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


def _with_ctx(day: date, fn: Callable[[Any], Any]) -> Any:
    """Run fn(ctx) with a fresh DB connection (sync; call through run_in_threadpool)."""
    from . import scoring

    try:
        st = open_store()
    except Exception:  # noqa: BLE001 - never leak DB details
        raise ApiError("database unavailable", 503) from None
    try:
        return fn(scoring.load_ctx(st, day))
    except scoring.ScoreError as e:
        raise ApiError(str(e), e.status) from None
    finally:
        st.close()


def _public_resp(key: str, r: dict[str, Any], ed: Any) -> dict[str, Any]:
    """What the page gets back for one stored response."""
    out = {"score": r.get("score"), "max": r.get("max"), "result": r.get("result"),
           "feedback": r.get("feedback"), "answer": r.get("answer"), "graded_by": r.get("grader")}
    if key == "interview" and ed.interview is not None:
        out["model_answer"] = ed.interview.model_answer  # unlocked only once he has answered
    return out


def _state(c: Any) -> dict[str, Any]:
    from . import scoring

    got = scoring.stored(c)
    return {
        "ok": True, "date": c.ed.date.isoformat(), "stored": c.edition_id is not None,
        "max": scoring.max_points(c.ed),
        "responses": {k: _public_resp(k, v, c.ed) for k, v in got.items() if k != "submit"},
        "submitted": (got.get("submit") or {}).get("answer"),
        "streak": scoring.streak_now(c.st, c.ed.date),
    }


def _grade_text(c: Any, key: str, text: str, request_ip: str) -> dict[str, Any]:
    from . import grading, scoring

    ed = c.ed
    prev = scoring.stored(c).get(key)
    if key == "interview":
        if ed.interview is None:
            raise ApiError("no interview in this edition")
        if prev:  # one attempt: the model answer is already unlocked
            return {**_public_resp(key, prev, ed), "already": True}
    elif prev and (prev.get("answer") or {}).get("text") == text and prev.get("grader") != "rules":
        return _public_resp(key, prev, ed)  # same sentence again: no new model call
    if not GRADE_LIMIT.allow(request_ip):
        raise ApiError("too many graded answers, try again later", 429)
    if key == "word":
        w = ed.word_wall
        g = grading.grade_sentence(w.word, w.meaning, text, day=ed.date, store=c.st)
        fb = {"feedback": g.data["feedback"], "better": g.data.get("better")}
        scoring.save(c, key, {"text": text}, g.data["points"], scoring.BASE_MAX["word"], g.data["result"], fb, g.model)
        res = {"score": g.data["points"], "max": scoring.BASE_MAX["word"], "result": g.data["result"], "feedback": fb,
               "answer": {"text": text}, "graded_by": g.model}
    else:
        iv = ed.interview
        g = grading.grade_interview(iv.question, iv.model_answer, text, day=ed.date, store=c.st)
        stars = int(g.data["score"])
        fb = {"stars": stars, "missed": g.data["missed"], "nice": g.data["nice"]}
        pts = round(stars * scoring.BASE_MAX["interview"] / 5, 1)
        scoring.save(c, key, {"text": text}, pts, scoring.BASE_MAX["interview"], None, fb, g.model)
        res = {"score": pts, "max": scoring.BASE_MAX["interview"], "result": None, "feedback": fb,
               "answer": {"text": text}, "graded_by": g.model, "model_answer": iv.model_answer}
    return res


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


@app.get("/api/state")
@_api
async def api_state(request: Request) -> JSONResponse:
    day = _date(request.query_params.get("date"))
    return JSONResponse(await run_in_threadpool(_with_ctx, day, _state))


@app.post("/api/response")
@_api
async def api_response(request: Request) -> JSONResponse:
    from . import scoring

    data = await _json_body(request)
    if set(data) - {"date", "key", "answer"}:
        raise ApiError("unexpected fields")
    day, key, answer = _date(data.get("date")), str(data.get("key") or ""), data.get("answer")
    if key not in (*TEXT_KEYS, "ws", "quiz", "spot", "sunday", "marks"):
        raise ApiError("unknown key")
    if not isinstance(answer, dict):
        raise ApiError("answer must be an object")
    ip = client_ip(request)
    if not RESP_LIMIT.allow(ip):
        raise ApiError("too many answers, slow down", 429)
    if key in TEXT_KEYS:
        try:
            text = scoring.TextAns.model_validate(answer).text
        except Exception:  # noqa: BLE001
            raise ApiError(f"answer.text must be 1-{scoring.MAX_TEXT} characters") from None
        if key == "word" and len(text) > 400:
            raise ApiError("keep the sentence under 400 characters")
        res = await run_in_threadpool(_with_ctx, day, lambda c: {**_grade_text(c, key, text, ip),
                                                                 "stored": c.edition_id is not None})
    else:
        res = await run_in_threadpool(_with_ctx, day, lambda c: {**scoring.record(c, key, answer),
                                                                 "stored": c.edition_id is not None})
    return JSONResponse({"ok": True, "key": key, **res})


@app.post("/api/grade")
@_api
async def api_grade(request: Request) -> JSONResponse:
    """Re-grade a stored text answer that got the rules fallback (grader was busy)."""
    from . import scoring

    data = await _json_body(request)
    day, key = _date(data.get("date")), str(data.get("key") or "")
    if key not in TEXT_KEYS:
        raise ApiError("only word or interview answers are graded")
    ip = client_ip(request)

    def run(c: Any) -> dict[str, Any]:
        prev = scoring.stored(c).get(key)
        if not prev:
            raise ApiError("nothing to grade yet", 404)
        if prev.get("grader") != "rules":
            return _public_resp(key, prev, c.ed)
        text = (prev.get("answer") or {}).get("text") or ""
        if key == "interview":  # allow the one re-grade the busy grader owed him
            c.st.run("DELETE FROM responses WHERE item_id = ?", (scoring.item_id(c, key),))
            c.st.commit()
        return _grade_text(c, key, text, ip)

    return JSONResponse({"ok": True, "key": key, **await run_in_threadpool(_with_ctx, day, run)})


@app.post("/api/read")
@_api
async def api_read(request: Request) -> JSONResponse:
    """Raw audio body (audio/webm, audio/mp4, audio/ogg ...); ?date=&seconds=. Audio is never stored."""
    from . import grading, scoring

    day = _date(request.query_params.get("date"))
    try:
        seconds = float(request.query_params.get("seconds") or 0)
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
    if not STT_LIMIT.allow(client_ip(request)):
        raise ApiError("too many recordings, try again later", 429)

    def run(c: Any) -> dict[str, Any]:
        if c.ed.read_aloud is None:
            raise ApiError("no read-aloud in this edition")
        try:
            tr = grading.transcribe(audio, ctype, seconds=seconds or 60, day=day, store=c.st)
        except grading.STTError:
            raise ApiError("could not listen to the recording right now", 502) from None
        r = grading.find_stumbles(c.ed.read_aloud.text, tr["text"], tr["words"])
        pts = grading.read_points(r["coverage"], r["accuracy"], scoring.BASE_MAX["read"])
        fb = {k: r[k] for k in ("stumbles", "stumble_idx", "coverage", "accuracy", "read_words")}
        scoring.save(c, "read", {"transcript": tr["text"][:6000], "seconds": round(seconds, 1)}, pts,
                     scoring.BASE_MAX["read"], None, fb, tr["model"])
        return {"score": pts, "max": scoring.BASE_MAX["read"], "feedback": fb, "graded_by": tr["model"],
                "stored": c.edition_id is not None}

    return JSONResponse({"ok": True, "key": "read", **await run_in_threadpool(_with_ctx, day, run)})


@app.post("/api/submit")
@_api
async def api_submit(request: Request) -> JSONResponse:
    from . import scoring

    data = await _json_body(request)
    day = _date(data.get("date"))
    if not RESP_LIMIT.allow(client_ip(request)):
        raise ApiError("too many requests", 429)
    summary = await run_in_threadpool(_with_ctx, day, lambda c: scoring.submit(c))
    return JSONResponse({"ok": True, "summary": summary})


# ---------------------------------------------------------------- auth (edition token -> cookie)
LOCKED_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Roz ka Akhbaar · locked</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f6f1e6;color:#2b2622;
font:17px/1.5 Georgia,serif}main{max-width:26rem;padding:2rem;text-align:center}
h1{font-size:1.6rem;margin:.4rem 0}p{color:#5d544c}.lock{font-size:2.6rem}</style></head>
<body><main><div class="lock">🔒</div><h1>This paper is delivered by hand</h1>
<p>Open today's edition from the link in your Todoist task. That link unlocks this browser for a few months.</p>
</main></body></html>"""
AUTH_FAILS = RateLimiter(((10, 600), (50, 86400)))  # bad tokens per client


def _locked(request: Request, code: int = 401) -> HTMLResponse | JSONResponse:
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": "locked: open the edition link first" if code == 401 else
                             "too many attempts"}, status_code=code)
    return HTMLResponse(LOCKED_HTML, status_code=code, headers={"Cache-Control": "no-store"})


def _same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if not origin or origin == "null":
        return origin is None
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return urlsplit(origin).netloc == host


@app.middleware("http")
async def edition_auth(request: Request, call_next):
    path = request.url.path
    if request.method == "POST" and path.startswith("/api/") and not _same_origin(request):
        return _bad("cross-site request refused", 403)
    if auth.is_public(path) or not auth.enforced():
        return await call_next(request)
    if auth.check_cookie(request.cookies.get(auth.cookie_name())):
        return await call_next(request)
    ip = client_ip(request)
    if AUTH_FAILS.over(ip):
        return _locked(request, 429)
    given = auth.request_token(request.headers, request.query_params)
    if not given or not auth.check_token(given):
        if given:
            AUTH_FAILS.allow(ip)  # count the failure
        return _locked(request)
    if request.method == "GET" and "t" in request.query_params and not path.startswith("/api/"):
        rest = [(k, v) for k, v in request.query_params.multi_items() if k != "t"]
        resp = RedirectResponse(path + ("?" + urlencode(rest) if rest else ""), status_code=303)
        resp.set_cookie(auth.cookie_name(), auth.cookie_value() or "", max_age=auth.cookie_max_age(),
                        httponly=True, secure=True, samesite="lax", path="/")
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp
    return await call_next(request)  # header token (scripts)


SITE.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
