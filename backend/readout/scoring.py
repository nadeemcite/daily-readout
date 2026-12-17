"""Responses, deterministic scoring, Submit & Score, streaks, badges, spaced repetition (P3).

One stored answer per edition item (unique index on responses.item_id): every POST upserts it.
Quiz / puzzle / spot answers are scored here in code from the edition content (never trusted from the
client). Text answers are graded in grading.py. Submitting computes the total, updates the streak and
badges, applies Lafzi spaced repetition to the words tested, and hands a numbers-only score summary
to the commit-3 hook (P5 turns that into a git commit; raw answers never leave the database).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import ROOT
from .puzzles import word_search
from .schema import Edition
from .store import Store, as_date, as_json

# Points per section (same as the page's scoreboard).
BASE_MAX = {"word": 2.0, "asked": 1.0, "tech": 1.0, "interview": 4.0, "read": 2.0, "ws": 4.0, "quiz": 3.0,
            "spot": 2.0, "comic": 1.0, "flashback": 1.0}
MARKS = ("asked", "tech", "comic", "flashback")
# key -> (items.section, items.position, items.kind)
ITEMS = {
    "word": ("word_wall", 0, "word"),
    "interview": ("interview", 0, "question"),
    "read": ("read_aloud", 0, "story"),
    "ws": ("puzzle", 100, "ws_found"),
    "quiz": ("puzzle", 101, "quiz"),
    "spot": ("puzzle", 102, "spot"),
    "sunday": ("sunday", 0, "mega_quiz"),
    "marks": ("submit", 1, "marks"),
    "submit": ("submit", 0, "submit"),
}
RESULT_RANK = {"missed": 0, "close": 1, "correct": 2}
MAX_TEXT = 4000


class ScoreError(ValueError):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ---------------------------------------------------------------- what an edition contains
def max_points(ed: Edition) -> dict[str, float]:
    present = {
        "word": True, "asked": bool(ed.asked and ed.asked.placement == "feature"), "tech": ed.tech_word is not None,
        "interview": ed.interview is not None, "read": ed.read_aloud is not None, "ws": True, "quiz": True,
        "spot": True, "comic": ed.comic is not None, "flashback": True,
    }
    out = {k: v for k, v in BASE_MAX.items() if present[k]}
    if ed.sunday:
        out["sunday"] = float(len(ed.sunday.mega_quiz))
    return out


def placed_words(ed: Edition) -> list[str]:
    pz = ed.puzzle
    _, placed = word_search([w.word for w in pz.word_search], pz.grid_size, seed=ed.date.isoformat())
    return [p.word for p in placed]


# ---------------------------------------------------------------- answer validation
class _Ans(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextAns(_Ans):
    text: str = Field(min_length=1, max_length=MAX_TEXT)

    @field_validator("text")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text is empty")
        return v


class WsAns(_Ans):
    found: list[str] = Field(max_length=20)


class PicksAns(_Ans):
    answers: dict[str, int | str] = Field(max_length=20)


class SpotAns(_Ans):
    picks: dict[str, str] = Field(max_length=5)


class MarksAns(_Ans):
    asked: bool = False
    tech: bool = False
    comic: bool = False
    flashback: bool = False


ANSWER_MODELS: dict[str, type[_Ans]] = {"word": TextAns, "interview": TextAns, "ws": WsAns, "quiz": PicksAns,
                                        "spot": SpotAns, "sunday": PicksAns, "marks": MarksAns}


# ---------------------------------------------------------------- deterministic scoring
def _qindex(k: str, n: int) -> int:
    if not k.isdigit() or int(k) >= n:
        raise ScoreError(f"unknown question {k!r}")
    return int(k)


def score_ws(ed: Edition, found: list[str]) -> tuple[dict[str, Any], float]:
    words = placed_words(ed)
    got = [w for w in words if w in {f.strip().upper() for f in found}]
    return {"found": got}, round(len(got) / len(words) * BASE_MAX["ws"], 1) if words else 0.0


def _right(q: Any, v: int | str) -> bool:
    if q.type == "blank":
        return str(v).strip().lower() in [a.lower() for a in [q.answer, *q.accept]]
    return isinstance(v, int) and not isinstance(v, bool) and v == q.answer


def score_quiz(qs: list[Any], answers: dict[str, int | str]) -> tuple[dict[str, Any], float, dict[int, bool]]:
    right: dict[int, bool] = {}
    clean: dict[str, int | str] = {}
    for k, v in answers.items():
        i = _qindex(k, len(qs))
        if isinstance(v, str) and len(v) > 60:
            raise ScoreError("answer too long")
        clean[str(i)] = v
        right[i] = _right(qs[i], v)
    return {"answers": clean, "right": {str(i): ok for i, ok in right.items()}}, float(sum(right.values())), right


def score_spot(ed: Edition, picks: dict[str, str]) -> tuple[dict[str, Any], float]:
    sp = ed.puzzle.spot_the_wrong_word
    right = {}
    clean = {}
    for k, w in picks.items():
        i = _qindex(k, len(sp))
        clean[str(i)] = w.strip().lower()[:40]
        right[str(i)] = clean[str(i)] == sp[i].wrong.lower()
    return {"picks": clean, "right": right}, round(sum(right.values()) * BASE_MAX["spot"] / len(sp), 1)


def score_marks(ed: Edition, m: MarksAns) -> tuple[dict[str, Any], float]:
    mx = max_points(ed)
    d = {k: bool(getattr(m, k)) and k in mx for k in MARKS}
    return d, float(sum(mx[k] for k, v in d.items() if v))


# ---------------------------------------------------------------- storage
@dataclass
class Ctx:
    """An edition being answered. edition_id is None for sample editions that are not in the database:
    answers are scored and graded the same way but not stored."""
    ed: Edition
    edition_id: int | None
    st: Store | None
    user_id: int | None = None  # whose answers (None only when there is no DB)
    is_owner: bool = True  # owner-only side effects: Lafzi spaced repetition, public score commit


def load_ctx(st: Store | None, day: date, samples_dir: Path | None = None, user: dict[str, Any] | None = None) -> Ctx:
    """`user` = {"id", "is_owner"}; None means the owner (CLI, scripts, the daily job)."""
    uid, owner = None, True
    if st is not None:
        if user is None:
            from .users import owner_id

            uid = owner_id(st)
        else:
            uid, owner = int(user["id"]), bool(user.get("is_owner"))
        row = st.one("SELECT id, content, status FROM editions WHERE edition_date = ?", (day.isoformat(),))
        if row:
            return Ctx(Edition.model_validate(as_json(row["content"])), int(row["id"]), st, uid, owner)
    from .render import CONTENT_DIR, load_edition

    path = (samples_dir or CONTENT_DIR) / f"{day.isoformat()}.json"
    if not path.is_file():
        raise ScoreError("no edition for that date", 404)
    return Ctx(load_edition(path), None, st, uid, owner)


def item_id(c: Ctx, key: str) -> int:
    assert c.st is not None and c.edition_id is not None
    section, pos, kind = ITEMS[key]
    row = c.st.one("SELECT id FROM items WHERE edition_id = ? AND section = ? AND position = ?",
                   (c.edition_id, section, pos))
    if row:
        return int(row["id"])
    return c.st.insert(
        f"INSERT INTO items (edition_id, section, position, kind, payload, max_score) VALUES (?, ?, ?, ?, {c.st.json_param()}, ?)",
        (c.edition_id, section, pos, kind, "{}", max_points(c.ed).get(key, 0.0)),
    )


def stored(c: Ctx) -> dict[str, dict[str, Any]]:
    """key -> stored response (answer, score, max_score, result, feedback, grader_model)."""
    if c.st is None or c.edition_id is None:
        return {}
    by_pos = {(s, p): k for k, (s, p, _) in ITEMS.items()}
    rows = c.st.all(
        "SELECT i.section, i.position, r.answer, r.score, r.max_score, r.result, r.feedback, r.grader_model "
        "FROM responses r JOIN items i ON i.id = r.item_id WHERE r.edition_id = ? AND r.user_id = ?",
        (c.edition_id, c.user_id))
    out = {}
    for r in rows:
        k = by_pos.get((r["section"], int(r["position"])))
        if k:
            out[k] = {"answer": as_json(r["answer"]), "score": r["score"], "max": r["max_score"],
                      "result": r["result"], "feedback": json.loads(r["feedback"]) if r["feedback"] else None,
                      "grader": r["grader_model"]}
    return out


def save(c: Ctx, key: str, answer: dict[str, Any], score: float | None, max_score: float | None,
         result: str | None = None, feedback: dict[str, Any] | None = None, grader: str | None = None) -> None:
    if c.st is None or c.edition_id is None:
        return
    iid = item_id(c, key)
    jp = c.st.json_param()
    fb = json.dumps(feedback, ensure_ascii=False) if feedback is not None else None
    params = (json.dumps(answer, ensure_ascii=False), score, max_score, result, fb, grader)
    if c.st.one("SELECT id FROM responses WHERE item_id = ? AND user_id = ?", (iid, c.user_id)):
        c.st.run(f"UPDATE responses SET answer = {jp}, score = ?, max_score = ?, result = ?, feedback = ?, "
                 "grader_model = ?, updated_at = CURRENT_TIMESTAMP WHERE item_id = ? AND user_id = ?",
                 (*params, iid, c.user_id))
    else:
        c.st.run(f"INSERT INTO responses (edition_id, item_id, user_id, answer, score, max_score, result, feedback, "
                 f"grader_model) VALUES (?, ?, ?, {jp}, ?, ?, ?, ?, ?)", (c.edition_id, iid, c.user_id, *params))
    c.st.commit()


# ---------------------------------------------------------------- deterministic responses (ws/quiz/spot/sunday/marks)
def record(c: Ctx, key: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Validate, merge with what is stored (first answer to a question counts), score, upsert.
    Returns {'score', 'max', 'answer'}."""
    mx = max_points(c.ed)
    if key not in ("ws", "quiz", "spot", "sunday", "marks") or (key != "marks" and key not in mx):
        raise ScoreError(f"unknown section {key!r} for this edition")
    try:
        ans = ANSWER_MODELS[key].model_validate(raw)
    except Exception as e:  # noqa: BLE001 - pydantic ValidationError
        raise ScoreError(f"invalid answer: {str(e).splitlines()[0][:120]}") from None
    old = (stored(c).get(key) or {}).get("answer") or {}
    if key == "ws":
        d, pts = score_ws(c.ed, list(dict.fromkeys([*old.get("found", []), *ans.found])))
    elif key in ("quiz", "sunday"):
        qs = c.ed.puzzle.quiz if key == "quiz" else c.ed.sunday.mega_quiz  # type: ignore[union-attr]
        d, pts, _ = score_quiz(qs, {**ans.answers, **old.get("answers", {})})
    elif key == "spot":
        d, pts = score_spot(c.ed, {**ans.picks, **old.get("picks", {})})
    else:
        merged = MarksAns(**{k: bool(getattr(ans, k)) or bool(old.get(k)) for k in MARKS})
        d, pts = score_marks(c.ed, merged)
    m = mx.get(key, float(sum(v for k, v in mx.items() if k in MARKS)))
    save(c, key, d, pts, m)
    return {"score": pts, "max": m, "answer": d}


# ---------------------------------------------------------------- streaks, badges, submit
def _row_streak(st: Store, day: date, uid: int | None) -> dict[str, Any] | None:
    return st.one("SELECT * FROM streaks WHERE day = ? AND user_id = ?", (day.isoformat(), uid))


def streak_now(st: Store | None, day: date, uid: int | None = None) -> dict[str, Any]:
    """Live masthead numbers for the edition dated `day`: current/best streak and yesterday's score."""
    if st is None:
        return {"current": None, "best": None, "yesterday": None}
    from .picker import streak_info

    if uid is None:
        from .users import owner_id

        uid = owner_id(st)
    cur, best, yesterday = streak_info(st, day, uid)
    row = _row_streak(st, day, uid)
    if row and int(row["completed"]):
        cur, best = int(row["current_streak"]), max(best, int(row["best_streak"]))
    return {"current": cur, "best": best, "yesterday": yesterday}


def badges_for(points: dict[str, float], mx: dict[str, float], answers: dict[str, Any], streak: int, pct: int) -> list[str]:
    b = []
    if "ws" in mx and points.get("ws", 0) >= mx["ws"]:
        b.append("🔎 Word Detective")
    if points.get("quiz", 0) >= mx["quiz"]:
        b.append("🧠 Quiz Whiz")
    if "read" in mx and points.get("read", 0) >= 0.75 * mx["read"]:
        b.append("🎙️ Brave Reader")
    if "interview" in mx and (answers.get("interview") or {}).get("stars", 0) >= 4:
        b.append("🎤 Arena Star")
    if points.get("word", 0) >= mx["word"]:
        b.append("✍️ Word Smith")
    if pct >= 80:
        b.append("🏆 Gold Star")
    for n, name in ((3, "🔥 3-day streak"), (7, "🔥 7-day streak"), (14, "🔥 2-week streak"), (30, "🔥 30-day streak"),
                    (100, "💯 100-day streak")):
        if streak == n:
            b.append(name)
    return b


def word_results(c: Ctx, got: dict[str, dict[str, Any]]) -> dict[str, str]:
    """word (lower) -> Lafzi result from today's answers: the sentence grade for the day's word,
    and each answered quiz question for the word it tests. Worst result wins."""
    res: dict[str, str] = {}

    def put(w: str, r: str) -> None:
        w = w.lower()
        res[w] = r if w not in res or RESULT_RANK[r] < RESULT_RANK[res[w]] else res[w]

    put(c.ed.word_wall.word, (got.get("word") or {}).get("result") or "missed")
    right = ((got.get("quiz") or {}).get("answer") or {}).get("right", {})
    for k, ok in right.items():
        q = c.ed.puzzle.quiz[int(k)]
        put(q.answer if q.type == "blank" else q.options[q.answer], "correct" if ok else "missed")
    return res


def submit(c: Ctx, *, hook: Any = None) -> dict[str, Any]:
    """Score everything stored, update streak + badges + spaced repetition, return the summary."""
    mx = max_points(c.ed)
    got = stored(c)
    points = {k: float((got.get(k) or {}).get("score") or 0) for k in mx if k not in MARKS}
    marks = (got.get("marks") or {}).get("answer") or {}
    for k in MARKS:
        if k in mx:
            points[k] = mx[k] if marks.get(k) else 0.0
    total, max_total = round(sum(points.values()), 1), round(sum(mx.values()), 1)
    pct = round(100 * total / max_total) if max_total else 0
    day = c.ed.date
    answers = {"interview": (got.get("interview") or {}).get("feedback") or {}}
    summary: dict[str, Any] = {
        "date": day.isoformat(), "edition_no": c.ed.masthead.edition_no, "kind": c.ed.kind,
        "score": total, "max": max_total, "pct": pct,
        "sections": {k: {"points": round(points[k], 1), "max": mx[k]} for k in mx},
        "answered": sorted(k for k in got if k not in ("submit",)),
    }
    if c.st is None or c.edition_id is None:  # sample edition: nothing stored
        summary.update(streak=None, best_streak=None, badges=badges_for(points, mx, answers, 0, pct), stored=False)
        return summary

    st = c.st
    uid = c.user_id
    prev_row = _row_streak(st, day, uid)
    first = not (prev_row and int(prev_row["completed"]))
    prev_ed = st.val("SELECT MAX(edition_date) FROM editions WHERE edition_date < ?", (day.isoformat(),))
    prev = _row_streak(st, as_date(prev_ed), uid) if prev_ed else None
    current = (int(prev["current_streak"]) + 1) if prev and int(prev["completed"]) else 1
    best = max(current, int(st.val("SELECT COALESCE(MAX(best_streak), 0) FROM streaks WHERE day <> ? AND user_id = ?",
                                   (day.isoformat(), uid)) or 0))
    badges = badges_for(points, mx, answers, current, pct)
    summary.update(streak=current, best_streak=best, badges=badges, stored=True)

    sr: dict[str, int] = {"correct": 0, "close": 0, "missed": 0}
    if first and c.is_owner:  # spaced repetition once per edition, owner's word bank only
        from .wordbank import record_result

        for w, r in word_results(c, got).items():
            row = st.one("SELECT id FROM words WHERE LOWER(word) = ? AND kind = 'english'", (w,))
            if row:
                record_result(st, int(row["id"]), r, day, note=f"edition {day.isoformat()}")
                sr[r] += 1
        summary["words"] = sr
    elif prev_row and prev_row.get("summary"):
        summary["words"] = (as_json(prev_row["summary"]) or {}).get("words", sr)

    jp = st.json_param()
    params = (c.edition_id, total, max_total, current, best, json.dumps(badges, ensure_ascii=False),
              json.dumps(summary, ensure_ascii=False))
    if prev_row:
        st.run(f"UPDATE streaks SET edition_id = ?, completed = 1, score = ?, max_score = ?, current_streak = ?, "
               f"best_streak = ?, badges = {jp}, summary = {jp}, completed_at = COALESCE(completed_at, CURRENT_TIMESTAMP) "
               "WHERE day = ? AND user_id = ?", (*params, day.isoformat(), uid))
    else:
        st.run(f"INSERT INTO streaks (edition_id, completed, score, max_score, current_streak, best_streak, badges, "
               f"summary, day, user_id, completed_at) VALUES (?, 1, ?, ?, ?, ?, {jp}, {jp}, ?, ?, CURRENT_TIMESTAMP)",
               (*params, day.isoformat(), uid))
    st.commit()
    save(c, "submit", summary, total, max_total)
    if c.is_owner:  # the public score history is the owner's only
        (hook or commit3_hook)(summary)
    return summary


# ---------------------------------------------------------------- commit-3 hook (interface only; P5 commits)
SUMMARY_DIR = ROOT / "data" / "score-summaries"
SUMMARY_KEYS = {"date", "edition_no", "kind", "score", "max", "pct", "sections", "answered", "streak",
                "best_streak", "badges", "words", "stored"}


def public_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Numbers and badges only. Raw answers, words and feedback never go to the public repo."""
    return {k: v for k, v in summary.items() if k in SUMMARY_KEYS}


def commit3_hook(summary: dict[str, Any]) -> Path:
    """Commit 3: write the numbers-only summary to data/score-summaries/<date>.json, then (when automation
    is armed) commit it as public/scores/<date>.json and push, in a background thread. A failure raises an
    alert for Bob; the next daily run retries it (daily.catch_up_scores)."""
    SUMMARY_DIR.mkdir(parents=True, exist_ok=True)
    p = SUMMARY_DIR / f"{summary['date']}.json"
    p.write_text(json.dumps(public_summary(summary), ensure_ascii=False, indent=2), encoding="utf-8")
    from .daily import commit3_async

    commit3_async(public_summary(summary))
    return p
