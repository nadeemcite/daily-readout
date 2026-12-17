"""JSON API for the Next.js frontend (Phase 1 of the restructure).

  GET /api/editions              newest first: date, kind, edition number, headline, word, tech term
  GET /api/editions/{date}       everything a page needs to render one edition (no hidden answers)
  GET /media/{date}/{file}       Phonon audio (story track, word clips) and the Sunday cover

Answers, grading and scoring stay on the existing /api/state, /api/response, /api/grade, /api/read,
/api/submit, /api/speak and /api/wish routes (app.py). Everything here needs a signed-in session
(the auth middleware in app.py guards /api/* and /media/*).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from . import tts
from .schema import Edition

router = APIRouter()
MEDIA_NAME = re.compile(r"^(read-[0-9a-f]{10}|clip-[0-9a-f]{12})\.mp3$|^cover\.(webp|png|jpeg)$")


def _store():
    from . import app as appmod  # tests replace app.open_store

    return appmod.open_store()


def _parse_day(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD") from None


def load_edition_for(day: date) -> tuple[Edition, bool]:
    """(edition, stored): the DB row if there is one, else a sample edition file."""
    from .scoring import load_ctx

    try:
        st = _store()
    except Exception:  # noqa: BLE001 - samples still work without the DB
        st = None
    try:
        c = load_ctx(st, day)
    except FileNotFoundError:
        raise HTTPException(404, "no edition for that date") from None
    except Exception as e:  # scoring.ScoreError and friends
        if getattr(e, "status", None) == 404 or "no edition" in str(e).lower():
            raise HTTPException(404, "no edition for that date") from None
        raise
    finally:
        if st is not None:
            st.close()
    return c.ed, c.edition_id is not None


def media_url(day: date, name: str) -> str:
    return f"/media/{day.isoformat()}/{name}"


def edition_payload(ed: Edition, stored: bool) -> dict[str, Any]:
    from .puzzles import word_search
    from .render import read_audio, voice_data
    from .scoring import max_points

    d = ed.model_dump(mode="json", exclude_none=True)
    if "interview" in d:  # revealed by /api/response after his own answer, never up front
        d["interview"]["model_answer_count"] = len(d["interview"].pop("model_answer", []))
        d["interview"].pop("demo_grade", None)
    for k in ("streak", "best_streak", "yesterday"):  # the owner's numbers: each user gets theirs from /api/state
        d["masthead"].pop(k, None)
    if "sunday" in d:
        d["sunday"].pop("report", None)  # per-user report card: /api/state "week"
    if "read_aloud" in d:
        d["read_aloud"].pop("demo_stumbles", None)
        d["read_aloud"].pop("speak", None)
    pz = ed.puzzle
    grid, placed = word_search([w.word for w in pz.word_search], pz.grid_size, seed=ed.date.isoformat())
    voice = voice_data(ed)
    ra = read_audio(ed)
    if ra:
        ra = {**ra, "src": media_url(ed.date, ra["src"])}
    cover = None
    if ed.sunday and ed.sunday.cover_image:
        from .sunday import cover_file

        if (src := cover_file(ed)) is not None:
            cover = media_url(ed.date, f"cover{src.suffix}")
    return {
        "edition": d,
        "stored": stored,
        "max": max_points(ed),
        "grid": grid,
        "words": [p.word for p in placed],
        "media": {"read": ra, "clips": {k: media_url(ed.date, n) for k, n in voice["clips"].items()}, "cover": cover},
        "say": voice["say"],
        "gloss": voice["gloss"],
    }


def _card(c: dict[str, Any], stored: bool) -> dict[str, Any]:
    """What an archive card shows."""
    return {"date": str(c["date"])[:10], "kind": c.get("kind", "regular"), "no": c["masthead"]["edition_no"],
            "headline": c["masthead"]["headline"], "word": (c.get("word_wall") or {}).get("word", ""),
            "term": (c.get("tech_word") or {}).get("term", ""), "sunday": bool(c.get("sunday")), "stored": stored}


@router.get("/api/editions")
def list_editions() -> dict[str, Any]:
    from .render import CONTENT_DIR, load_edition
    from .store import as_json

    out: dict[str, dict[str, Any]] = {}
    for f in sorted(CONTENT_DIR.glob("*.json")):
        try:
            ed = load_edition(f)
        except Exception:  # noqa: BLE001 - a broken sample must not hide the rest
            continue
        out[ed.date.isoformat()] = _card(ed.model_dump(mode="json"), False)
    try:
        st = _store()
        try:
            for r in st.all("SELECT edition_date, content FROM editions ORDER BY edition_date"):
                c = as_json(r["content"])
                day = str(r["edition_date"])[:10]
                out[day] = {**_card(c, True), "date": day}
        finally:
            st.close()
    except Exception:  # noqa: BLE001 - DB down: samples only
        pass
    return {"ok": True, "editions": sorted(out.values(), key=lambda e: e["date"], reverse=True)}


@router.get("/api/editions/{day}")
async def get_edition(day: str) -> dict[str, Any]:
    ed, stored = await run_in_threadpool(load_edition_for, _parse_day(day))
    return {"ok": True, **edition_payload(ed, stored)}


@router.get("/media/{day}/{name}")
async def media(day: str, name: str) -> FileResponse:
    d = _parse_day(day)
    if not MEDIA_NAME.match(name):
        raise HTTPException(404)
    if name.startswith("cover."):
        ed, _ = await run_in_threadpool(load_edition_for, d)
        from .sunday import cover_file

        path = cover_file(ed)
        if path is None or path.suffix != "." + name.split(".")[1]:
            raise HTTPException(404)
    else:
        path = tts.AUDIO_DIR / d.isoformat() / name
        if not path.is_file():
            raise HTTPException(404)
    return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})

