"""Topic selection (Plan.md › Topic selection logic + Curiosity Inbox). Code picks; the model only writes.

- English word: the most overdue word (a word he got wrong comes back first, the next day); a word
  featured but not graded yet is skipped for 3 days. No word due -> a brand-new word.
- Puzzle words: 3 other due words (topped up with recent ones so the word search has 4-5).
- Tech word + interview: the next topic in topics.yaml; first unused term/angle (DB prevents repeats).
  An interview scored < 3 brings its topic back 3-4 days later.
- Read-aloud theme by weekday; paper flashback in series order.
- Wishes: never on the day added; <= 1 per edition; >= 1 every 3 days while the queue isn't empty;
  high priority first, then oldest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import yaml

from . import ROOT, papers, scenes
from .config import local_tz
from .store import Store, as_date, as_json, as_utc

TOPICS_FILE = ROOT / "topics.yaml"
THEMES = {
    0: "AI news",
    1: "science",
    2: "history",
    3: "tech story",
    4: "funny",
    5: "travel or sports",
    6: "special",
}
MAX_PUZZLE_WORD = 14
PUZZLE_WORDS = 5  # main word + others in the word search
GRADE_SKIP_DAYS = 3
TECH_HINTS = re.compile(
    r"\b(ai|ml|llms?|gpt|models?|neural|gpus?|transformers?|embeddings?|tokens?|rag|agents?|python|algorithms?|"
    r"databases?|apis?|prompts?|fine[- ]?tun\w*|quantiz\w*|diffusion|attention|vectors?|kubernetes|docker|"
    r"cloud|code|coding|software|machine learning|deep learning|inference|training|dataset|cpu|cache)\b",
    re.I,
)
STORY_HINTS = re.compile(r"\b(story|stories|kahani|history|itihaas|who was|kaun th[aei]|how did|kaise hua|why did|legend)\b", re.I)


@dataclass
class WordPick:
    word: str
    id: int | None = None
    source: str = "lafzi"
    overdue_days: int = 0
    meaning: str | None = None
    example: str | None = None


@dataclass
class TopicPick:
    id: str
    name: str
    term: str
    animation: str
    angle: str
    revisit: bool = False


@dataclass
class WishPick:
    id: int
    text: str
    priority: str
    placement: str  # feature | tech_word | story


@dataclass
class Picks:
    day: date
    edition_no: int
    word: WordPick | None  # None -> the writer invents a brand-new word
    puzzle_words: list[WordPick]
    known_words: list[str]
    topic: TopicPick
    theme: str
    paper: papers.Paper
    wish: WishPick | None
    queued_after: int
    streak: int = 0
    best_streak: int = 0
    yesterday: dict[str, float] | None = None
    notes: list[str] = field(default_factory=list)


def is_puzzle_word(w: str) -> bool:
    return w.isascii() and w.isalpha() and 3 <= len(w) <= MAX_PUZZLE_WORD


# ---------------------------------------------------------------- history helpers
def _items(st: Store, section: str, day: date) -> list[dict[str, Any]]:
    """`section` items of every OTHER edition, oldest first. Later-dated editions count too: an edition
    made ahead of time (or a test run for a future date) must not hand its word/topic out again."""
    rows = st.all(
        "SELECT e.edition_date, i.word_id, i.payload FROM items i JOIN editions e ON e.id = i.edition_id "
        "WHERE i.section = ? AND e.edition_date <> ? ORDER BY e.edition_date, i.position",
        (section, day.isoformat()),
    )
    for r in rows:
        r["edition_date"], r["payload"] = as_date(r["edition_date"]), as_json(r["payload"]) or {}
    return rows


# ---------------------------------------------------------------- words
def _eligible_words(st: Store, day: date) -> list[dict[str, Any]]:
    rows = st.all(
        "SELECT id, word, source, due_date, last_seen, last_result, meaning, example FROM words "
        "WHERE kind = 'english' AND due_date IS NOT NULL AND due_date <= ?",
        (day.isoformat(),),
    )
    featured: dict[int, date] = {}
    for it in _items(st, "word_wall", day):
        if it["word_id"] and (day - it["edition_date"]).days <= GRADE_SKIP_DAYS:
            featured[it["word_id"]] = it["edition_date"]
    out = []
    for r in rows:
        r["due_date"], r["last_seen"] = as_date(r["due_date"]), as_date(r["last_seen"])
        f = featured.get(r["id"])
        if f and (r["last_seen"] is None or r["last_seen"] < f):
            continue  # shown recently and not graded yet
        out.append(r)
    # wrong answers first (they are due the next day), then most overdue, then oldest id
    out.sort(key=lambda r: (r["last_result"] != "missed", r["due_date"], r["id"]))
    return out


def _wp(r: dict[str, Any], day: date) -> WordPick:
    due = as_date(r.get("due_date"))
    return WordPick(r["word"], r["id"], r["source"] if r["source"] in ("lafzi", "new") else "lafzi",
                    max(0, (day - due).days) if due else 0, r.get("meaning"), r.get("example"))


def pick_words(st: Store, day: date) -> tuple[WordPick | None, list[WordPick]]:
    due = _eligible_words(st, day)
    main = _wp(due[0], day) if due else None
    others = [_wp(r, day) for r in due[1:] if is_puzzle_word(r["word"])][:3]
    need = PUZZLE_WORDS - (1 if main is None or is_puzzle_word(main.word) else 0)
    if len(others) < need:  # top up with recently seen/added words so the search has enough words
        taken = {w.word for w in others} | ({main.word} if main else set())
        recent = st.all(
            "SELECT id, word, source, due_date, meaning, example FROM words WHERE kind = 'english' "
            "ORDER BY COALESCE(last_seen, added_on, due_date) DESC, id DESC LIMIT 60"
        )
        for r in recent:
            if len(others) >= need:
                break
            if r["word"] not in taken and is_puzzle_word(r["word"]):
                others.append(_wp(r, day))
                taken.add(r["word"])
    return main, others


# ---------------------------------------------------------------- tech topic + interview
def load_topics() -> list[dict[str, Any]]:
    return yaml.safe_load(TOPICS_FILE.read_text(encoding="utf-8"))["topics"]


def _owner(st: Store) -> int:
    from .users import owner_id

    return owner_id(st)


def _interview_score(st: Store, day: date, topic: str) -> float | None:
    """Lowest Arena score (1-5 scale) for `topic` in the edition dated `day`, if graded."""
    rows = st.all(
        "SELECT r.score, r.max_score, i.payload FROM responses r JOIN items i ON i.id = r.item_id "
        "JOIN editions e ON e.id = i.edition_id WHERE i.section = 'interview' AND e.edition_date = ? "
        "AND r.score IS NOT NULL AND r.user_id = ?",  # the shared edition follows the owner's practice
        (day.isoformat(), _owner(st)),
    )
    scores = [
        5 * float(r["score"]) / float(r["max_score"]) if r["max_score"] else float(r["score"])
        for r in rows if (as_json(r["payload"]) or {}).get("topic") == topic
    ]
    return min(scores) if scores else None


def pick_topic(st: Store, day: date, topics: list[dict[str, Any]] | None = None) -> TopicPick:
    topics = topics or load_topics()
    by_id = {t["id"]: t for t in topics}
    iv = _items(st, "interview", day)
    tech = _items(st, "tech_word", day)

    revisit = None
    for it in iv:  # weak topic from 3-4 days ago, not yet revisited
        t = it["payload"].get("topic")
        if t in by_id and 3 <= (day - it["edition_date"]).days <= 4:
            score = _interview_score(st, it["edition_date"], t)
            later = any(x["payload"].get("topic") == t and x["edition_date"] > it["edition_date"] for x in iv)
            if score is not None and score < 3 and not later:
                revisit = t
                break
    if revisit:
        topic = by_id[revisit]
    else:
        last = next((x["payload"].get("topic") for x in reversed(iv) if not x["payload"].get("revisit")), None)
        ids = [t["id"] for t in topics]
        topic = topics[(ids.index(last) + 1) % len(topics)] if last in ids else topics[0]

    def first_unused(options: list[str], used: list[tuple[date, str]]) -> str:
        last_use = {o: max((d for d, u in used if u == o), default=None) for o in options}
        fresh = [o for o in options if last_use[o] is None]
        return fresh[0] if fresh else min(options, key=lambda o: last_use[o])

    terms = [t["term"] for t in topic["terms"]]
    term = first_unused(terms, [(x["edition_date"], x["payload"].get("term")) for x in tech])
    angle = first_unused(topic["angles"], [(x["edition_date"], x["payload"].get("angle")) for x in iv])
    anim = animation_for(topic, term)
    return TopicPick(topic["id"], topic["name"], term, anim, angle, revisit=bool(revisit))


def animation_for(topic: dict[str, Any], term: str) -> str:
    """Term `animation:` > topic `scene:` > keyword match on the term > generic step-through."""
    t = next((t for t in topic["terms"] if t["term"] == term), {})
    anim = t.get("animation") or topic.get("scene") or scenes.scene_for(term)
    return anim if anim in scenes.ANIMATIONS else "steps"


# ---------------------------------------------------------------- paper, theme
def pick_paper(st: Store, day: date) -> papers.Paper:
    fb = [x for x in _items(st, "flashback", day) if x["payload"].get("series_no")]
    return papers.next_paper(fb[-1]["payload"]["series_no"] if fb else None)


def theme_for(day: date) -> str:
    return THEMES[day.weekday()]


# ---------------------------------------------------------------- wishes
def wish_placement(text: str) -> str:
    if STORY_HINTS.search(text):
        return "story"
    terms = {t["term"].lower() for tp in load_topics() for t in tp["terms"]}
    if TECH_HINTS.search(text) or any(t in text.lower() for t in terms):
        return "tech_word"
    return "feature"


def pick_wish(st: Store, day: date) -> tuple[WishPick | None, int]:
    """(wish to use today or None, queued count after today's pick)."""
    tz = local_tz(day)
    queued = st.all("SELECT id, text, priority, added_at FROM wishes WHERE status = 'queued'")
    eligible = [w for w in queued if as_utc(w["added_at"]).astimezone(tz).date() < day]
    if not eligible:
        return None, len(queued)
    recent = st.val(
        "SELECT COUNT(*) FROM wishes w JOIN editions e ON e.id = w.used_in_edition "
        "WHERE e.edition_date >= ? AND e.edition_date < ?",
        ((day - timedelta(days=2)).isoformat(), day.isoformat()),
    )
    has_high = any(w["priority"] == "high" for w in eligible)
    if recent and not has_high:
        return None, len(queued)  # one was used in the last 2 days; the 3-day rule is still met
    eligible.sort(key=lambda w: (w["priority"] != "high", as_utc(w["added_at"]), w["id"]))
    w = eligible[0]
    return WishPick(w["id"], w["text"], w["priority"], wish_placement(w["text"])), len(queued) - 1


# ---------------------------------------------------------------- masthead numbers
def edition_no(st: Store, day: date) -> int:
    row = st.one("SELECT edition_no FROM editions WHERE edition_date = ?", (day.isoformat(),))
    if row:
        return int(row["edition_no"])
    return int(st.val("SELECT COALESCE(MAX(edition_no), 0) FROM editions") or 0) + 1


def streak_info(st: Store, day: date, uid: int | None = None) -> tuple[int, int, dict[str, float] | None]:
    """Streak numbers for user `uid` (default: the owner) before the edition dated `day`."""
    if uid is None:
        from .users import owner_id

        uid = owner_id(st)
    y = st.one("SELECT completed, score, max_score, current_streak FROM streaks WHERE day = ? AND user_id = ?",
               ((day - timedelta(days=1)).isoformat(), uid))
    best = int(st.val("SELECT COALESCE(MAX(best_streak), 0) FROM streaks WHERE day < ? AND user_id = ?",
                      (day.isoformat(), uid)) or 0)
    if not y:
        return 0, best, None
    cur = int(y["current_streak"]) if y["completed"] else 0
    score = {"score": float(y["score"]), "max": float(y["max_score"])} if y["score"] is not None and y["max_score"] else None
    return cur, max(best, cur), score


# ---------------------------------------------------------------- all together
def pick(st: Store, day: date) -> Picks:
    word, others = pick_words(st, day)
    wish, queued_after = pick_wish(st, day)
    streak, best, yesterday = streak_info(st, day)
    known = [r["word"] for r in st.all("SELECT word FROM words WHERE kind = 'english'")]
    return Picks(
        day=day, edition_no=edition_no(st, day), word=word, puzzle_words=others, known_words=known,
        topic=pick_topic(st, day), theme=theme_for(day), paper=pick_paper(st, day),
        wish=wish, queued_after=queued_after, streak=streak, best_streak=best, yesterday=yesterday,
    )
