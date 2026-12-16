"""FastAPI app. P1: serves the static site. P3 adds /api/response, grading, auth."""

from __future__ import annotations

from fastapi import FastAPI, Request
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


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


SITE.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
