"""Sunday special (P5): the week's report card, a mega-quiz on the week's words and an OpenAI cover.

On a Sunday the regular edition is generated as usual, then `make_special` turns it into kind "sunday":
  report     Mon-Sat from the DB (word of each edition, submitted score/max, done or missed)
  mega_quiz  one question per word of the week (one model call, validated; deterministic fallback)
  cover      one OpenAI image (gpt-image-2, low quality, webp), cached in data/covers by prompt hash, so a
             re-run never pays twice. The prompt holds no personal words: only the public tech terms.
"""

from __future__ import annotations

import base64
import hashlib
import json
import random
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from pydantic import Field

from . import ROOT, generator, llm
from .config import load_config
from .generator import Attempts, GenerationError, _ask
from .schema import MCQ, Edition, Strict
from .store import Store, as_date, as_json

COVER_DIR = ROOT / "data" / "covers"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

ImageTransport = Callable[[dict[str, Any]], dict[str, Any]]


class SpecialOut(Strict):
    cover_title: str = Field(max_length=60)
    cover_blurb: str = Field(max_length=240)
    teacher_note: str = Field(max_length=240)
    mega_quiz: list[MCQ] = Field(min_length=3, max_length=8)


def settings() -> dict[str, Any]:
    s = ((load_config().get("automation") or {}).get("sunday")) or {}
    return {"model": s.get("cover_model", "gpt-image-2"), "size": s.get("cover_size", "1024x1024"),
            "quality": s.get("cover_quality", "low"), "format": s.get("cover_format", "webp"),
            "usd": float(s.get("usd_per_cover_estimate", 0.02))}


# ---------------------------------------------------------------- the week
def week(st: Store, day: date, uid: int | None = None) -> list[dict[str, Any]]:
    """Mon..Sat before this Sunday: word, meaning, tech term, and user `uid`'s score (default: the owner)."""
    if uid is None:
        from .users import owner_id

        uid = owner_id(st)
    start = day - timedelta(days=6)
    eds = {as_date(r["edition_date"]): r for r in st.all(
        "SELECT edition_date, content FROM editions WHERE edition_date >= ? AND edition_date < ? ORDER BY edition_date",
        (start.isoformat(), day.isoformat()))}
    scores = {as_date(r["day"]): r for r in st.all(
        "SELECT day, completed, score, max_score FROM streaks WHERE day >= ? AND day < ? AND user_id = ?",
        (start.isoformat(), day.isoformat(), uid))}
    out = []
    for i in range(6):
        d = start + timedelta(days=i)
        r = eds.get(d)
        if not r:
            continue
        c = as_json(r["content"]) if not isinstance(r["content"], dict) else r["content"]
        s = scores.get(d)
        out.append({"date": d, "day": DAYS[d.weekday()], "word": c["word_wall"]["word"],
                    "meaning": c["word_wall"]["meaning"],
                    "term": (c.get("tech_word") or {}).get("term"),
                    "score": float(s["score"]) if s and s["score"] is not None else 0.0,
                    "max": float(s["max_score"]) if s and s["max_score"] else 20.0,
                    "done": bool(s and int(s["completed"] or 0))})
    return out


def quiz_words(st: Store, wk: list[dict[str, Any]], ed: Edition) -> list[tuple[str, str]]:
    """The week's words (plus today's) with meanings; topped up from the bank so there are at least 3."""
    seen, out = set(), []
    for w, m in [(x["word"], x["meaning"]) for x in wk] + [(ed.word_wall.word, ed.word_wall.meaning)]:
        if w.lower() not in seen:
            seen.add(w.lower())
            out.append((w, m))
    if len(out) < 3:
        for r in st.all("SELECT word, meaning FROM words WHERE kind = 'english' AND meaning IS NOT NULL "
                        "AND meaning <> '' ORDER BY last_seen IS NULL, last_seen DESC, id DESC LIMIT 10"):
            if r["word"].lower() not in seen and len(out) < 4:
                seen.add(r["word"].lower())
                out.append((r["word"], r["meaning"]))
    return out


def fallback_quiz(words: list[tuple[str, str]], day: date) -> list[MCQ]:
    rng = random.Random(day.toordinal())
    pool = [m for _, m in words] + ["to make something louder", "a kind of fruit", "very old and broken"]
    qs = []
    for w, m in words[:7]:
        wrong = [x for x in dict.fromkeys(pool) if x != m]
        rng.shuffle(wrong)
        opts = [m] + wrong[:3]
        rng.shuffle(opts)
        qs.append(MCQ(q=f"“{w}” means…", options=opts, answer=opts.index(m), why=f"{w}: {m}."))
    return qs


def prompt(wk: list[dict[str, Any]], words: list[tuple[str, str]]) -> str:
    done = sum(1 for x in wk if x["done"])
    lines = "\n".join(f'- "{w}": {m}' for w, m in words)
    return (f"It is Sunday. Write the weekly special for a cheerful personal English newspaper.\n"
            f"There were {len(wk)} editions this week. Every reader gets this same page, so never mention "
            "anyone's name, score or progress.\n"
            f"Words of the week (with meanings):\n{lines}\n\n"
            "1. cover_title: a fun 3-7 word title for the week.\n"
            "2. cover_blurb: one or two friendly sentences about the week.\n"
            "3. teacher_note: one warm, specific sentence of encouragement (plain English, no emoji spam).\n"
            "4. mega_quiz: exactly one multiple-choice question per word above, in the same order. "
            "Use the word itself in the question, 4 short options, exactly one correct; `answer` is the "
            "0-based index of the correct option; `why` is one short sentence.")


def check(words: list[tuple[str, str]]) -> Callable[[SpecialOut], None]:
    def _c(o: SpecialOut) -> None:
        if len(o.mega_quiz) != min(len(words), 8):
            raise ValueError(f"need exactly {min(len(words), 8)} questions, got {len(o.mega_quiz)}")
        for (w, _), q in zip(words, o.mega_quiz):
            if not 0 <= q.answer < len(q.options):
                raise ValueError(f"answer index out of range for '{w}'")
            if w.lower() not in q.q.lower():
                raise ValueError(f"question {o.mega_quiz.index(q) + 1} must use the word '{w}'")
    return _c


# ---------------------------------------------------------------- cover
def cover_prompt(day: date, wk: list[dict[str, Any]]) -> str:
    """Public-safe: only tech terms from the public topic list, never his English words."""
    from .gitflow import _topic_terms

    terms = [x["term"] for x in wk if x.get("term") and x["term"] in _topic_terms()][:4]
    motif = f" Small playful icons hinting at: {', '.join(terms)}." if terms else ""
    return ("Cheerful hand-drawn newspaper cover illustration for a Sunday special edition: a bright sun over "
            "rolling green hills, a friendly octopus reading a folded newspaper at a café table, warm pastel "
            f"palette, clean flat vector style, lots of empty sky at the top, no text, no letters.{motif}")


def _openai_images(body: dict[str, Any]) -> dict[str, Any]:
    from .secrets import get_secret

    key = get_secret("openai_api_key")
    req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=json.dumps(body).encode(),
                                 method="POST", headers={"Authorization": f"Bearer {key}",
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OpenAI images HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"OpenAI images unreachable: {e}") from None


def make_cover(day: date, text: str, *, transport: ImageTransport | None = None,
               cover_dir: Path | None = None) -> tuple[Path, bool, float]:
    """(file, from_cache, est_cost_usd). Cached by model+size+quality+prompt: never paid twice."""
    s = settings()
    d = cover_dir or COVER_DIR
    key = hashlib.sha256(json.dumps([s["model"], s["size"], s["quality"], s["format"], text]).encode()).hexdigest()[:12]
    path = d / f"{day.isoformat()}-{key}.{s['format']}"
    if path.is_file() and path.stat().st_size > 0:
        return path, True, 0.0
    body = {"model": s["model"], "prompt": text, "size": s["size"], "quality": s["quality"], "n": 1,
            "output_format": s["format"]}
    if s["format"] in ("webp", "jpeg"):
        body["output_compression"] = 70
    r = (transport or _openai_images)(body)
    b64 = (r.get("data") or [{}])[0].get("b64_json")
    if not b64:
        raise RuntimeError("OpenAI images: no image in the response")
    d.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(b64))
    _log_cover(day, s, r)
    return path, False, s["usd"]


def _log_cover(day: date, s: dict[str, Any], r: dict[str, Any]) -> None:
    from datetime import datetime, timezone

    log = ROOT / "data" / "logs" / "images.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "date": day.isoformat(),
                             "model": s["model"], "size": s["size"], "quality": s["quality"],
                             "usage": r.get("usage"), "est_cost_usd": s["usd"]}) + "\n")


# ---------------------------------------------------------------- assemble
def make_special(day: date, *, store: Store | None = None, transport: llm.Transport | None = None,
                 image_transport: ImageTransport | None = None, cover: bool = True,
                 cover_dir: Path | None = None, write_file: bool = True) -> tuple[Edition, list[str]]:
    """Turn the (already generated) edition for this Sunday into the Sunday special. Idempotent."""
    st = store or Store.open()
    notes: list[str] = []
    row = st.one("SELECT id, content FROM editions WHERE edition_date = ?", (day.isoformat(),))
    if not row:
        raise FileNotFoundError(f"no edition for {day}")
    ed = Edition.model_validate(as_json(row["content"]) if not isinstance(row["content"], dict) else row["content"])
    wk = week(st, day)
    words = quiz_words(st, wk, ed)
    if ed.sunday is None:
        cfg = load_config().get("llm", {})
        models = list(cfg.get("content_models") or ["deepseek-v4.1-flash", "kimi-k3"])
        att = Attempts()
        try:
            out, _ = _ask(SpecialOut, prompt(wk, words[:8]), purpose="sunday", temperature=0.4, max_tokens=2500,
                          day=day, store=st, models=models, check=check(words[:8]), attempts=att, transport=transport)
            block = out.model_dump()
        except GenerationError as e:
            notes.append(f"sunday text fell back to the template: {e}")
            done = sum(1 for x in wk if x["done"])
            block = {"cover_title": "Your Week in Words",
                     "cover_blurb": f"{len(wk)} editions this week. Here's your report card, then "
                                    "lock the words in with the mega-quiz.",
                     "teacher_note": "Steady practice beats cramming. See you tomorrow!",
                     "mega_quiz": [q.model_dump() for q in fallback_quiz(words, day)]}
        report = [{"day": x["day"], "word": x["word"], "score": x["score"], "max": x["max"], "done": x["done"]}
                  for x in wk] or [{"day": DAYS[day.weekday()], "word": ed.word_wall.word, "score": 0, "max": 20,
                                    "done": False}]
        block["report"] = report
    else:
        block = ed.sunday.model_dump(exclude_none=True)
    if cover and not block.get("cover_image"):
        try:
            path, cached, cost = make_cover(day, cover_prompt(day, wk), transport=image_transport, cover_dir=cover_dir)
            block["cover_image"] = path.name
            notes.append(f"cover {'cached' if cached else 'generated'} (~${cost:.3f})")
        except Exception as e:  # noqa: BLE001 - a cover is nice to have; the edition still goes out
            notes.append(f"cover failed: {str(e)[:200]}")
    d = ed.model_dump(mode="json", exclude_none=True)
    d.update(kind="sunday", sunday=block)
    new = Edition.model_validate(d)
    jp = st.json_param()
    st.run(f"UPDATE editions SET kind = 'sunday', content = {jp} WHERE id = ?",
           (new.model_dump_json(exclude_none=True), row["id"]))
    st.commit()
    if write_file:
        (generator.CONTENT_DIR / f"{day.isoformat()}.json").write_text(
            json.dumps(new.model_dump(mode="json", exclude_none=True), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
    return new, notes


def cover_file(ed: Edition, cover_dir: Path | None = None) -> Path | None:
    if ed.sunday and ed.sunday.cover_image:
        p = (cover_dir or COVER_DIR) / ed.sunday.cover_image
        return p if p.is_file() else None
    return None
