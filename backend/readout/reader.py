"""What one reader sees and does: the cards for a day, answers, score, streak.

- The reading day is the newest day with content that has started where the reader is (`local`, from their browser). The next
  day's content is made earlier and stays hidden until then.
- Streak: any answer in a scoring category, or one revised word, counts for the reading day, also when the answer is to
  an older day's content.
- Score: every scoring category gives up to 10 points. A day's total is out of the scoring categories the reader had on
  that day; the row keeps them, so changing categories later never alters a past score.
Rows in `streaks` are kept for ever; content and answers go after KEEP_DAYS (cleanup.py)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from . import inbox, revision
from .categories import CATEGORIES, DEFAULTS
from .categories.base import MarkOpts
from .config import local_tz
from .speech import sentence_ids, spoken
from .store import Store, as_date, as_json

KEEP_DAYS = 14


class ReaderError(ValueError):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ---------------------------------------------------------------- days
def clock() -> datetime:
    return datetime.now(timezone.utc)


def local_day(tz: str | None) -> date:
    """Today's date in the browser's timezone; India's for an unknown one."""
    now = clock()
    try:
        return now.astimezone(ZoneInfo(tz or "")).date()
    except (ValueError, OSError, LookupError):
        return now.astimezone(local_tz(now.date())).date()


def reading_day(st: Store, local: date | None = None) -> date | None:
    """Without `local`: the newest day there is."""
    if local is None:
        return as_date(st.val("SELECT MAX(day) FROM daily_content"))
    return as_date(st.val("SELECT MAX(day) FROM daily_content WHERE day <= ?", (local.isoformat(),)))


def _day_before(st: Store, day: date) -> date | None:
    """The previous day that had anything to read, so a night without content breaks nobody's streak."""
    days = [as_date(st.val(f"SELECT MAX({c}) FROM {t} WHERE {c} < ?", (day.isoformat(),)))  # noqa: S608 - fixed names
            for t, c in (("content_history", "day"), ("editions", "edition_date"))]
    return max((d for d in days if d), default=None)


def categories_of(st: Store, uid: int) -> list[str]:
    on = {r["category"] for r in st.all("SELECT category FROM user_categories WHERE user_id = ?", (uid,))}
    return [k for k in CATEGORIES if k in (on or DEFAULTS)]


# ---------------------------------------------------------------- answers, score, streak
def _answers(st: Store, uid: int, day: date) -> dict[str, dict[str, dict[str, Any]]]:
    """category -> part -> stored answer."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for r in st.all("SELECT c.category, a.part, a.answer, a.score, a.result, a.feedback, a.grader_model FROM content_answers a "
                    "JOIN daily_content c ON c.id = a.content_id WHERE a.user_id = ? AND c.day = ?", (uid, day.isoformat())):
        out.setdefault(r["category"], {})[r["part"]] = {
            "answer": as_json(r["answer"]), "score": float(r["score"] or 0), "result": r["result"],
            "feedback": json.loads(r["feedback"]) if r["feedback"] else None, "grader": r["grader_model"]}
    return out


def _row(st: Store, uid: int, day: date | None) -> dict[str, Any] | None:
    return st.one("SELECT * FROM streaks WHERE user_id = ? AND day = ?", (uid, day.isoformat())) if day else None


def _score(st: Store, uid: int, day: date, today: date | None) -> dict[str, Any]:
    """{score, max, categories: {key: [points, out of]}} from what is stored now."""
    row = _row(st, uid, day)
    frozen = (as_json(row["summary"]) or {}).get("categories") if row and row["summary"] else None
    if frozen and day != today:
        keys = list(frozen)
    else:
        there = {r["category"] for r in st.all("SELECT category FROM daily_content WHERE day = ?", (day.isoformat(),))}
        keys = [k for k in categories_of(st, uid) if CATEGORIES[k].scored and k in there]
    got = _answers(st, uid, day)
    cats = {k: [round(sum(a["score"] for a in got.get(k, {}).values()), 1), sum(CATEGORIES[k].parts.values())]
            for k in keys if k in CATEGORIES}
    return {"score": round(sum(v[0] for v in cats.values()), 1), "max": round(sum(v[1] for v in cats.values()), 1),
            "categories": cats}


def _save_day(st: Store, uid: int, day: date, today: date | None, *, active: bool) -> None:
    """Write the day's score; `active` also counts the day for the streak. Doesn't commit."""
    row, s = _row(st, uid, day), _score(st, uid, day, today)
    done, current = bool(row and row["completed"]), int(row["current_streak"]) if row else 0
    if active and not done:
        before = _row(st, uid, _day_before(st, day))
        done, current = True, int(before["current_streak"]) + 1 if before and before["completed"] else 1
    best = max(current, int(st.val("SELECT COALESCE(MAX(best_streak), 0) FROM streaks WHERE user_id = ?", (uid,))))
    jp = st.json_param()
    st.run(f"INSERT INTO streaks (user_id, day, completed, score, max_score, current_streak, best_streak, summary) "
           f"VALUES (?, ?, ?, ?, ?, ?, ?, {jp}) ON CONFLICT (user_id, day) DO UPDATE SET completed = excluded.completed, "
           "score = excluded.score, max_score = excluded.max_score, current_streak = excluded.current_streak, "
           "best_streak = excluded.best_streak, summary = excluded.summary",
           (uid, day.isoformat(), int(done), s["score"], s["max"], current, best, json.dumps({"categories": s["categories"]})))


def rescore_today(st: Store, uid: int, local: date | None = None) -> None:
    """After a change of categories: today's total follows, older days stay."""
    day = reading_day(st, local)
    if _row(st, uid, day):
        _save_day(st, uid, day, day, active=False)  # type: ignore[arg-type]
        st.commit()


def streak(st: Store, uid: int, local: date | None = None) -> dict[str, Any]:
    """`current` still shows yesterday's streak until today is missed; `today` = already counted."""
    day = reading_day(st, local)
    row = _row(st, uid, day)
    today = bool(row and row["completed"])
    if not today:
        row = _row(st, uid, _day_before(st, day)) if day else None
    return {"current": int(row["current_streak"]) if row and row["completed"] else 0, "today": today,
            "best": int(st.val("SELECT COALESCE(MAX(best_streak), 0) FROM streaks WHERE user_id = ?", (uid,)))}


def answer(st: Store, user: dict[str, Any], content_id: int, part: str, raw: Any, charge: Any = lambda: None,
           local: date | None = None) -> dict[str, Any]:
    """Mark, store (the better of two tries counts), then update score, streak and the revision list."""
    uid = int(user["id"])
    row = st.one("SELECT day, category, content FROM daily_content WHERE id = ?", (content_id,))
    if row is None or row["category"] not in CATEGORIES or part not in CATEGORIES[row["category"]].parts:
        raise ReaderError("this page has changed, please reload", 404)
    day, cat = as_date(row["day"]), CATEGORIES[row["category"]]
    assert day is not None
    if local and day > local:
        raise ReaderError("this day has not started yet", 404)
    content = cat.content.model_validate(as_json(row["content"]))
    old = _answers(st, uid, day).get(cat.key, {}).get(part)
    new = cat.mark(part, content, raw, old, MarkOpts(day, st, charge))
    top = cat.parts[part]
    if old is None or new.score >= old["score"] or old["grader"] == "rules":  # a real grade replaces a rough one
        jp = st.json_param()
        st.run(f"INSERT INTO content_answers (user_id, content_id, part, answer, score, max_score, result, feedback, "
               f"grader_model) VALUES (?, ?, ?, {jp}, ?, ?, ?, ?, ?) ON CONFLICT (user_id, content_id, part) DO UPDATE SET "
               "answer = excluded.answer, score = excluded.score, result = excluded.result, feedback = excluded.feedback, "
               "grader_model = excluded.grader_model",
               (uid, content_id, part, json.dumps(new.answer, ensure_ascii=False), new.score, top, new.result,
                json.dumps(new.feedback, ensure_ascii=False) if new.feedback else None, new.grader))
    today = reading_day(st, local) or day
    if cat.key == "vocabulary" and new.result:
        help_ = _help(st, [content_id], user.get("help_lang")).get(content_id) or {}
        revision.enroll(st, uid, today, word=content.word, meaning=content.meaning, examples=content.examples,
                        help_meaning=help_.get("meaning"), result=new.result)
    if day != today:
        _save_day(st, uid, day, today, active=False)
    _save_day(st, uid, today, today, active=True)
    st.commit()
    return {"answer": new.answer, "score": new.score, "max": top, "result": new.result, "feedback": new.feedback,
            "grader": new.grader, "best": max(new.score, old["score"] if old else 0.0),
            "day_score": _score(st, uid, day, today), "streak": streak(st, uid, local)}


def revise(st: Store, user: dict[str, Any], word_id: int, said: str, local: date | None = None) -> dict[str, Any]:
    uid, day = int(user["id"]), reading_day(st, local) or date.today()
    r = revision.check(st, uid, day, word_id, said)
    if r is None:
        raise ReaderError("this word is already done for today", 409)
    _save_day(st, uid, day, day, active=True)
    st.commit()
    return {**r, "streak": streak(st, uid, local)}


# ---------------------------------------------------------------- the page
def _help(st: Store, ids: list[int], lang: str | None) -> dict[int, Any]:
    if not ids or lang in (None, "none"):
        return {}
    marks = ", ".join("?" * len(ids))
    return {int(r["content_id"]): as_json(r["help"]) for r in st.all(
        f"SELECT content_id, help FROM content_help WHERE lang = ? AND content_id IN ({marks})", (lang, *ids))}


def _media(day: date, key: str, content: Any) -> dict[str, Any]:
    """Audio links. `say` = the text behind each speaker button, for a clip that is not built."""
    from . import tts
    from .categories.run import audio_dir

    track, clips = CATEGORIES[key].speech(content)
    folder, base = audio_dir(day, key), f"/media/{day.isoformat()}/{key}"
    out: dict[str, Any] = {"clips": {k: f"{base}/{n}" for k, n in tts.built_clips(clips, folder).items()},
                           "say": {k: t for k, (t, _) in clips.items()}, "read": None}
    if track:
        out["say"][key] = track
        if m := tts.load_track(track, folder):
            words = content.text.split(" ")
            out["read"] = {"src": f"{base}/{m['file']}", "sentences": m["sentences"], "sentenceOf": sentence_ids(words),
                           "weights": [max(1, len(spoken(w))) for w in words]}
    return out


def _history(st: Store, uid: int, last: date) -> list[dict[str, Any]]:
    """The days still open, newest first, with how the reader did."""
    since = (last - timedelta(days=KEEP_DAYS - 1)).isoformat()
    mine = {as_date(r["day"]): r for r in st.all("SELECT * FROM streaks WHERE user_id = ? AND day >= ?", (uid, since))}
    days = [as_date(r["day"]) for r in st.all("SELECT DISTINCT day FROM daily_content WHERE day >= ? AND day <= ? ORDER BY day DESC",
                                        (since, last.isoformat()))]
    return [{"day": d.isoformat(), "done": bool(r and r["completed"]), "score": r and r["score"], "max": r and r["max_score"]}
            for d in days if d for r in (mine.get(d),)]


def page(st: Store, user: dict[str, Any], day: date | None = None, local: date | None = None) -> dict[str, Any]:
    """Everything the home page (or an older day's page) shows this reader."""
    uid, today = int(user["id"]), reading_day(st, local)
    streak_, keys = streak(st, uid, local), categories_of(st, uid)
    if day and local and day > local:
        raise ReaderError("this day has not started yet", 404)
    day = day or today
    out: dict[str, Any] = {"ok": True, "user": user, "today": today and today.isoformat(), "local": local and local.isoformat(), "day": None, "streak": streak_,
                           "cards": [], "days": _history(st, uid, today) if today else [], "score": None,
                           "revision": revision.cards(st, uid, today or date.today()),
                           "asked": inbox.page(st, user, day)}
    if day is None:
        return out
    rows = {r["category"]: r for r in st.all("SELECT id, category, content FROM daily_content WHERE day = ?", (day.isoformat(),))}
    if not rows:
        raise ReaderError("nothing to read for that day", 404)
    help_ = _help(st, [int(r["id"]) for r in rows.values()], user.get("help_lang"))
    got = _answers(st, uid, day)
    for k in keys:
        cat, r = CATEGORIES[k], rows.get(k)
        card: dict[str, Any] = {"key": k, "name": cat.name, "scored": cat.scored, "id": None}
        if r:
            content = cat.content.model_validate(as_json(r["content"]))
            card.update(id=int(r["id"]), content=cat.public(content, day), help=help_.get(int(r["id"])), parts=cat.parts,
                        media=_media(day, k, content), answers=got.get(k, {}))
        out["cards"].append(card)
    return {**out, "day": day.isoformat(), "score": _score(st, uid, day, today)}
