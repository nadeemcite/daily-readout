"""The nightly 14-day cleanup. Deleted: older content, its help, answers and audio, answered questions, old editions, and cached speech and
model replies nobody used for 14 days. Kept: streaks, scores, revision lists, and the short list of used words and topics."""

from __future__ import annotations

import re
import shutil
import time
from datetime import date, timedelta
from pathlib import Path

from . import llm, tts
from .reader import KEEP_DAYS, reading_day
from .store import Store, as_date, as_json


def _old_files(folder: Path) -> int:
    limit, n = time.time() - KEEP_DAYS * 86400, 0
    for f in folder.glob("*") if folder.is_dir() else ():
        if f.is_file() and max(f.stat().st_mtime, f.stat().st_atime) < limit:
            f.unlink()
            n += 1
    return n


def _remember_edition(st: Store, day: date, c: dict) -> None:
    """The topics of an old one-page edition, so the categories that take them over don't repeat them."""
    topics = {"tech_word": (c.get("tech_word") or {}).get("term"), "interview": (c.get("interview") or {}).get("topic"),
              "research_paper": (c.get("flashback") or {}).get("paper")}
    for key, topic in topics.items():
        if topic:
            st.run("INSERT INTO content_history (day, category, topic) VALUES (?, ?, ?) ON CONFLICT (day, category) DO NOTHING",
                   (day.isoformat(), key, topic))


def run(st: Store, day: date) -> str:
    """Counted back from the newest content, so nights without new content never empty the site."""
    newest = min(day, reading_day(st) or day)
    first = newest - timedelta(days=KEEP_DAYS)  # the oldest day that stays: one extra, the newest has not started everywhere
    for r in st.all("SELECT edition_date, content FROM editions"):
        _remember_edition(st, as_date(r["edition_date"]), as_json(r["content"]))  # type: ignore[arg-type]
    gone = st.run("DELETE FROM daily_content WHERE day < ?", (first.isoformat(),))
    gone += st.run("DELETE FROM editions WHERE edition_date < ?", (first.isoformat(),))
    gone += st.run("DELETE FROM questions WHERE answer_day < ?", (first.isoformat(),))
    st.commit()
    folders = [d for d in (tts.AUDIO_DIR.glob("*") if tts.AUDIO_DIR.is_dir() else ())
               if d.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", d.name) and d.name < first.isoformat()]
    for d in folders:
        shutil.rmtree(d)
    files = sum(_old_files(f) for f in (tts.CACHE_DIR, tts.AUDIO_DIR / "ondemand", llm.CACHE_DIR))
    return f"kept {first} and later; removed {gone} items, {len(folders)} audio folders, {files} cached files"
