"""Word revision: every user's own list. A word joins once its question is answered; missed words come back in 1 day,
close ones in 3, correct ones in 7, then 14, then 30 days. The card is built by code from the saved meaning and
sentences, so it costs no model call. Counts for the streak, not for the score."""

from __future__ import annotations

import re
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Any

from .puzzles import uses_word
from .store import Store, as_date

PER_DAY = 5
STEPS = (7, 14, 30)
CLOSE = 0.75  # how alike a misspelt answer must be to count as close
RANK = {"missed": 0, "close": 1, "correct": 2}


def next_review(stage: int, result: str) -> tuple[int, int]:
    """(new stage, days until the next review). stage = correct answers in a row, up to 3."""
    if result == "missed":
        return 0, 1
    if result == "close":
        return stage, 3
    if result == "correct":
        stage = min(stage + 1, len(STEPS))
        return stage, STEPS[stage - 1]
    raise ValueError(f"unknown result {result!r}")


def enroll(st: Store, uid: int, day: date, *, word: str, meaning: str, examples: list[str], help_meaning: str | None,
           result: str) -> None:
    """Add a word the user has just answered. A second, better answer the same day moves its date. Doesn't commit."""
    row = st.one("SELECT id, added_on, times_seen, last_result FROM revision WHERE user_id = ? AND LOWER(word) = ?",
                 (uid, word.lower()))
    stage, days = next_review(0, result)
    due = (day + timedelta(days=days)).isoformat()
    if row is None:
        st.run("INSERT INTO revision (user_id, word, meaning, help_meaning, example, example2, stage, due_date, added_on, "
               "last_result) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id, word) DO NOTHING",
               (uid, word, meaning, help_meaning, *(examples + [None, None])[:2], stage, due, day.isoformat(), result))
    elif as_date(row["added_on"]) == day and not row["times_seen"] and RANK[result] > RANK[row["last_result"] or "missed"]:
        st.run("UPDATE revision SET stage = ?, due_date = ?, last_result = ? WHERE id = ?", (stage, due, result, row["id"]))


def _hide(text: str, word: str) -> str:
    return re.sub(rf"(?<!\w){re.escape(word)}\w*", "____", text, flags=re.I)


def _left(st: Store, uid: int, day: date) -> int:
    done = int(st.val("SELECT COUNT(*) FROM revision WHERE user_id = ? AND last_seen = ?", (uid, day.isoformat())))
    return max(0, PER_DAY - done)


def cards(st: Store, uid: int, day: date) -> dict[str, Any]:
    """Today's words, without the answers. Words already being revised go first, so a long list never holds them up."""
    rows = st.all("SELECT * FROM revision WHERE user_id = ? AND due_date <= ? AND (last_seen IS NULL OR last_seen < ?) "
                  "ORDER BY CASE WHEN last_seen IS NULL THEN 1 ELSE 0 END, due_date, id", (uid, day.isoformat(), day.isoformat()))
    out = []
    for r in rows[:_left(st, uid, day)]:
        w = r["word"]
        sentence = next((s for s in (r["example"], r["example2"]) if s and uses_word(s, w)), None)
        out.append({"id": int(r["id"]), "meaning": _hide(r["meaning"], w), "sentence": _hide(sentence, w) if sentence else None,
                    "help": _hide(r["help_meaning"], w) if r["help_meaning"] else None,
                    "first": w[:1], "letters": len(w)})
    return {"cards": out, "waiting": max(0, len(rows) - len(out)),
            "total": int(st.val("SELECT COUNT(*) FROM revision WHERE user_id = ?", (uid,)))}


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s'-]", "", s.lower()).split())


def judge(word: str, said: str) -> str:
    a, b = _norm(word), _norm(said)
    if a == b:
        return "correct"
    return "close" if b and SequenceMatcher(None, a, b).ratio() >= CLOSE else "missed"


def check(st: Store, uid: int, day: date, word_id: int, said: str) -> dict[str, Any] | None:
    """Mark one revision card and set its next date; None if it is not due for this user. Doesn't commit."""
    r = st.one("SELECT * FROM revision WHERE id = ? AND user_id = ? AND due_date <= ? AND (last_seen IS NULL OR last_seen < ?)",
               (word_id, uid, day.isoformat(), day.isoformat()))
    if r is None or not _left(st, uid, day):
        return None
    result = judge(r["word"], said)
    stage, days = next_review(int(r["stage"]), result)
    due = day + timedelta(days=days)
    st.run("UPDATE revision SET stage = ?, due_date = ?, last_seen = ?, last_result = ?, times_seen = times_seen + 1, "
           "times_correct = times_correct + ? WHERE id = ?",
           (stage, due.isoformat(), day.isoformat(), result, int(result == "correct"), r["id"]))
    return {"result": result, "word": r["word"], "meaning": r["meaning"],
            "examples": [x for x in (r["example"], r["example2"]) if x], "days": days}
