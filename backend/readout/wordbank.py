"""Lafzi word bank -> readout DB (one-time, idempotent seed) + spaced-repetition rules.

Source (read-only): github.com/nadyth/my-lab, "20_Learning/Improve English/Improve English Resources/"
word-bank.md and review-log.md, fetched with `gh api` using the nadyth account's token (never
printed, never stored). Nothing from my-lab is written to this repo: it is personal data and
lives only in the database. After the seed, Readout owns the list.

Lafzi rules: missed -> +1 day, close -> +3 days, correct -> +7, then +14, then +30.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import quote

from .store import Store, as_date

REPO = "nadyth/my-lab"
FOLDER = "20_Learning/Improve English/Improve English Resources"
FILES = ("word-bank.md", "review-log.md")
CORRECT_STEPS = (7, 14, 30)
RESULTS = ("missed", "close", "correct")


# ---------------------------------------------------------------- spaced repetition
def next_review(stage: int, result: str) -> tuple[int, int]:
    """(new_stage, interval_days). stage = how many correct steps in a row (0..3)."""
    if result == "missed":
        return 0, 1
    if result == "close":
        return stage, 3
    if result == "correct":
        stage = min(stage + 1, len(CORRECT_STEPS))
        return stage, CORRECT_STEPS[stage - 1]
    raise ValueError(f"unknown result {result!r}")


def record_result(st: Store, word_id: int, result: str, on: date, note: str | None = None) -> date:
    """Apply a graded result (P3 calls this) and return the new due date. Commits."""
    w = st.one("SELECT stage, times_seen, times_correct FROM words WHERE id = ?", (word_id,))
    if not w:
        raise KeyError(word_id)
    stage, interval = next_review(int(w["stage"]), result)
    due = on + timedelta(days=interval)
    st.run(
        "UPDATE words SET stage = ?, interval_days = ?, due_date = ?, last_seen = ?, last_result = ?, "
        "times_seen = times_seen + 1, times_correct = times_correct + ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (stage, interval, due.isoformat(), on.isoformat(), result, int(result == "correct"), word_id),
    )
    st.run(
        "INSERT INTO word_reviews (word_id, reviewed_on, kind, result, source, ext_ref, note) "
        "VALUES (?, ?, 'review', ?, 'readout', ?, ?) ON CONFLICT DO NOTHING",
        (word_id, on.isoformat(), result, f"readout:{on.isoformat()}:{word_id}:{result}", note),
    )
    st.commit()
    return due


# ---------------------------------------------------------------- parsing
@dataclass
class BankWord:
    word: str
    meaning: str
    example: str
    added: date | None
    reviews: int
    last_reviewed: date | None
    next_due: date | None
    draft: bool


@dataclass
class LogEvent:
    on: date
    word: str
    kind: str  # taught | review
    result: str | None
    ref: str
    note: str = field(repr=False, default="")


def _d(s: str) -> date | None:
    s = s.strip()
    return date.fromisoformat(s) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else None


def parse_bank(md: str) -> list[BankWord]:
    out = []
    for ln in md.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if not ln.startswith("|") or len(cells) != 7 or cells[0] in ("Word", "") or re.fullmatch(r"[-: ]+", cells[0]):
            continue
        word, meaning, example, added, reviews, last, due = cells
        draft = meaning.startswith("(draft)")
        out.append(BankWord(word, meaning.removeprefix("(draft)").strip(), example, _d(added),
                            int(reviews) if reviews.isdigit() else 0, _d(last), _d(due), draft))
    return out


def _clauses(text: str) -> list[str]:
    """Split on '. ' outside parentheses."""
    out, depth, cur = [], 0, []
    for i, ch in enumerate(text):
        depth += ch == "("
        depth -= ch == ")" and depth > 0
        cur.append(ch)
        if ch == "." and depth == 0 and (i + 1 == len(text) or text[i + 1] == " "):
            out.append("".join(cur).strip())
            cur = []
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return out


_RESULT = re.compile(r"\b(missed|close|correct)\b", re.I)
_TAUGHT = re.compile(r"\bnew words? (.+?) taught\b")


def _combine(results: list[str]) -> str:
    s = set(results)
    return s.pop() if len(s) == 1 else "close"


def parse_log(md: str, words: list[str]) -> list[LogEvent]:
    """Turn Lafzi's free-text log into events. Results: a clause naming a word + missed/close/correct;
    a result clause naming no word applies to the line's subject words (its first clause)."""
    pats = {w: re.compile(rf"(?<![\w-]){re.escape(w)}(?![\w-])") for w in words}
    found = lambda s: [w for w, p in pats.items() if p.search(s)]  # noqa: E731
    events: list[LogEvent] = []
    for ln in md.splitlines():
        m = re.match(r"^- (\d{4}-\d{2}-\d{2})[^:]*:\s*(.+)$", ln.strip())
        if not m:
            continue
        on, body = date.fromisoformat(m.group(1)), m.group(2)
        ref = "review-log:" + hashlib.sha1(ln.strip().encode()).hexdigest()[:12]
        if t := _TAUGHT.search(body):
            for w in found(t.group(1)):
                events.append(LogEvent(on, w, "taught", None, ref + ":taught", ln))
            continue  # teaching sessions carry no graded results ("results pending")
        cl = _clauses(body)
        subject = found(cl[0]) if cl else []
        res: dict[str, list[str]] = {}
        for c in cl:
            if re.search(r"\b(queue|due today|pending)\b", c, re.I):
                continue
            hits = [h.lower() for h in _RESULT.findall(c)]
            if not hits:
                continue
            for w in found(c) or subject:
                res.setdefault(w, []).extend(hits)
        for w, rs in res.items():
            events.append(LogEvent(on, w, "review", _combine(rs), ref + ":review", ln))
    return events


# ---------------------------------------------------------------- import
def fetch_from_github() -> tuple[str, str]:
    """Read both files via `gh api` as nadyth. The token goes only into the child env."""
    tok = subprocess.run(["gh", "auth", "token", "-u", "nadyth"], capture_output=True, text=True, check=True).stdout.strip()
    env = {**os.environ, "GH_TOKEN": tok}
    out = []
    for f in FILES:
        r = subprocess.run(
            ["gh", "api", f"repos/{REPO}/contents/{quote(FOLDER)}/{f}", "-H", "Accept: application/vnd.github.raw"],
            capture_output=True, text=True, env=env, timeout=60,
        )
        if r.returncode != 0:
            raise RuntimeError(f"gh api {REPO}/{f} failed: {r.stderr.strip()[:200]}")
        out.append(r.stdout)
    return out[0], out[1]


def import_bank(st: Store, bank_md: str, log_md: str) -> dict[str, int]:
    """Seed words + review history. Idempotent: existing words are never overwritten
    (Readout owns their schedule after the first import); review events dedupe on ext_ref."""
    bank = parse_bank(bank_md)
    events = parse_log(log_md, [b.word for b in bank])
    by_word: dict[str, list[LogEvent]] = {}
    for ev in events:
        by_word.setdefault(ev.word, []).append(ev)
    stats = {"words": len(bank), "inserted": 0, "existing": 0, "reviews": 0}
    for b in bank:
        stage, last_result, correct = 0, None, 0
        for ev in sorted(by_word.get(b.word, []), key=lambda e: e.on):
            if ev.result:
                stage, _ = next_review(stage, ev.result)
                last_result, correct = ev.result, correct + (ev.result == "correct")
        row = st.one("SELECT id FROM words WHERE word = ? AND kind = 'english'", (b.word,))
        if row:
            wid = row["id"]
            stats["existing"] += 1
        else:
            interval = (b.next_due - b.last_reviewed).days if b.next_due and b.last_reviewed else 1
            wid = st.insert(
                "INSERT INTO words (word, kind, meaning, example, source, stage, interval_days, due_date, "
                "last_seen, last_result, times_seen, times_correct, added_on, draft) "
                "VALUES (?, 'english', ?, ?, 'lafzi', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (b.word, b.meaning, b.example, stage, max(interval, 1), _iso(b.next_due), _iso(b.last_reviewed),
                 last_result, b.reviews, correct, _iso(b.added), int(b.draft)),
            )
            stats["inserted"] += 1
        for ev in by_word.get(b.word, []):
            stats["reviews"] += st.run(
                "INSERT INTO word_reviews (word_id, reviewed_on, kind, result, source, ext_ref, note) "
                "VALUES (?, ?, ?, ?, 'lafzi', ?, ?) ON CONFLICT DO NOTHING",
                (wid, ev.on.isoformat(), ev.kind, ev.result, ev.ref, ev.note[:500]),
            )
    st.commit()
    return stats


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


__all__ = ["next_review", "record_result", "parse_bank", "parse_log", "import_bank", "fetch_from_github", "as_date"]
