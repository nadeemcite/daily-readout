"""FastAPI app: serves the static site + POST /api/wish (P2). P3 adds /api/response, grading, auth."""

from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import ROOT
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


@app.middleware("http")
async def edition_auth(request: Request, call_next):
    """Edition-link token check. Plumbing only in P2: a no-op until config auth.enforce is true (P3)."""
    from . import auth

    if auth.enforced() and request.url.path.startswith(("/e/", "/api/")):
        if not auth.allowed(auth.request_token(request.headers, request.query_params)):
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
    return await call_next(request)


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


SITE.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
