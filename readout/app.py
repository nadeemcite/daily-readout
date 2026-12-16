"""FastAPI app. P1: serves the static site. P3 adds /api/response, grading, auth."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import ROOT
from .config import load_config

SITE = ROOT / load_config()["site"]["out_dir"]

app = FastAPI(title="Daily Readout", docs_url=None, redoc_url=None)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


SITE.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=SITE, html=True), name="site")
