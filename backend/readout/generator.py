"""Daily generator: picks (code) -> content (Ollama, strict JSON) -> validated Edition -> DB + JSON + HTML.

Flow (Plan.md › Daily flow):
  1. picker.pick(): word, puzzle words, topic/term/angle, story theme, paper, wish.
  2. Writer call (creative, low temperature) + clue call (temperature 0), each validated against a
     pydantic schema. On invalid output: the next model retries with the error fed
     back (the writer gets three tries, the other calls two).
  3. If that fails too: a deterministic "lite" edition from word-bank data (no model at all).
  4. Store the edition + items in the DB, write content/editions/<date>.json, render HTML.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError

from . import llm, picker, scenes
from .config import load_config
from .picker import Picks, WordPick, is_puzzle_word
from .puzzles import PuzzleWord, build_puzzle, uses_word
from .render import CONTENT_DIR
from .schema import Comic, Edition, Strict
from .store import Store

TAGLINE = "Words, tech & tales — fresh every evening"
T = TypeVar("T", bound=BaseModel)
WRITER_TRIES = 3  # first model, second model, first model again
STORY_WORDS = (150, 200)  # accepted length; keep inside schema.ReadAloud, which the live API enforces too
# "At most N" lists where dropping the extras loses nothing (models often send one too many).
TRIM = {("word", "synonyms"): 4, ("word", "opposites"): 3, ("tech", "facts"): 3, ("story", "tricky_words"): 6}


class GenerationError(RuntimeError):
    pass


# ---------------------------------------------------------------- what the model writes
class WordDraft(Strict):
    word: str
    part_of_speech: str
    ipa: str
    say_it: str = Field(description="simple respelling like muh-TIK-yuh-luhs")
    meaning: str
    hinglish_hint: str = Field(description="one line in Roman Hindi/Hinglish")
    examples: list[str] = Field(min_length=2, max_length=2)
    synonyms: list[str] = Field(default=[], max_length=4)
    opposites: list[str] = Field(default=[], max_length=3)
    sentence_prompt: str = Field(description="a fun prompt asking the reader to write their own sentence with the word")
    illustration: Literal[scenes.MOTIFS] | None = Field(default=None, description="animated art motif that fits the meaning")


class StepDraft(Strict):
    label: str = Field(max_length=24)
    caption: str = Field(max_length=160)


class TechDraft(Strict):
    expansion: str
    one_liner: str
    analogy: str
    interview_line: str
    steps: list[StepDraft] = Field(min_length=3, max_length=6)
    tokens: list[str] = Field(default=[], max_length=8, description="labels for the animation scene (see prompt)")
    facts: list[str] = Field(default=[], max_length=3)


class InterviewDraft(Strict):
    question: str
    hint: str
    model_answer: list[str] = Field(min_length=3, max_length=6)


class StoryDraft(Strict):
    title: str
    text: str = Field(description="about 185 words, 15-17 sentences, no digits")
    speak: str = Field(description="exactly the same sentences as text, with every number/symbol/acronym written as spoken words")
    tricky_words: list[str] = Field(default=[], max_length=6)


class FlashDraft(Strict):
    authors: str
    paragraph: str
    fun_fact: str


class AskedDraft(Strict):
    title: str
    paragraphs: list[str] = Field(min_length=2, max_length=3)
    fun_fact: str


class WriterOut(Strict):
    headline: str
    forecast: str
    word: WordDraft
    tech: TechDraft
    interview: InterviewDraft
    story: StoryDraft
    comic: Comic
    flashback: FlashDraft
    asked: AskedDraft | None = None


class ClueDraft(Strict):
    word: str
    clue: str = Field(max_length=70, description="short word-search clue, must not contain the word")
    meaning: str = Field(max_length=120, description="plain meaning, must not contain the word")
    sentence_a: str = Field(description="natural sentence using the exact word once")
    sentence_b: str = Field(description="a different natural sentence using the exact word once")


class CluesOut(Strict):
    words: list[ClueDraft] = Field(min_length=4, max_length=8)


# ---------------------------------------------------------------- prompts
SYSTEM = (
    "You write content for 'Roz ka Akhbaar' (The Daily Readout), a colorful kids-newspaper-style daily "
    "edition shared by many readers: adults (many from India) improving their English vocabulary and "
    "preparing for AI/ML engineering interviews. Talk to the reader as 'you'; never name, describe or "
    "invent a specific real reader. Voice: playful, warm, clear, simple English; Hinglish in Roman script "
    "where asked. Facts must be accurate; never invent numbers, dates or quotes you are unsure of. "
    "Reply with ONE JSON object that matches the given JSON schema exactly; no markdown, no extra keys."
)

COMIC_PROMPT = (
    "Write an original 3-panel joke starring Pixel (a curious robot, who='pixel') and Zara (a smart girl, "
    "who='zara'). Start with a small everyday problem, make it worse in panel two, and end panel three on a "
    "surprising punchline that pays off the setup. Build the joke around one recognizable Harry Potter "
    "reference, such as a Sorting Hat decision, a mischievous spell, or an inconvenient invisibility cloak. "
    "Work the reference into what goes wrong or how the characters react. Pick whichever reference best fits "
    "the day's word, and make the joke understandable even to someone who has never read the books. "
    "Give each panel 1-2 short lines. Let Pixel be confidently wrong sometimes and Zara tease him or get "
    "caught out herself. Use contractions, quick reactions, and playful banter. Use the exact word of the day "
    "naturally in the dialogue and show its meaning through what happens. Skip definitions, morals, and any "
    "line after the punchline that explains the joke. Choose a scene from: " + ", ".join(scenes.COMIC_SCENES)
    + ". Per panel, mood is an object keyed by character, like {\"pixel\": \"worried\", \"zara\": \"smug\"}, never a "
    "plain string; its values are: happy, proud, worried, shocked, smug. Per panel, prop is one of: "
    + ", ".join(scenes.COMIC_PROPS) + " or null. Add an optional sound effect (sfx, max 12 characters) to at "
    "most two panels. Choose an action from: " + ", ".join(scenes.COMIC_ACTIONS)
    + ". The actor doing the action is 'pixel' or 'zara'."
)


def _clean_meaning(m: str | None) -> str | None:
    if not m:
        return None
    m = re.sub(r"\s*\((?:Nadeem|draft)[^)]*\)", "", m).strip()
    return m[:220]


def writer_prompt(p: Picks) -> str:
    w, t = p.word, p.topic
    wish = p.wish
    if w:
        word_part = (f'English word of the day: "{w.word}" (from the word bank). Reference meaning: '
                     f'{_clean_meaning(w.meaning) or "n/a"}. Keep "word" exactly "{w.word}".')
    else:
        avoid = ", ".join(sorted(p.known_words)[:200])
        word_part = ("No word is due today: choose ONE useful, single-word English vocabulary word (B2-C1 level, "
                     "letters only, 4-14 letters) that is NOT in this list: " + avoid)
    tech_subject = (f'the concept a reader asked about: "{wish.text}"' if wish and wish.placement == "tech_word"
                    else f'"{t.term}" (topic: {t.name})')
    theme = f'a reader\'s question: "{wish.text}"' if wish and wish.placement == "story" else p.theme
    anim = tech_animation(p)
    labels = (f" tokens = {scenes.SCENE_LABELS[anim]} (3-8 labels, each at most 16 characters); they label the "
              f"objects in a 3D '{anim}' animation, so they must fit {tech_subject}." if scenes.needs_labels(anim)
              else " tokens = [].")
    motifs = "; ".join(f"{k} ({v})" for k, v in scenes.MOTIF_HINTS.items())
    lines = [
        f"Edition date: {p.day:%A, %-d %B %Y}.",
        "",
        f"word: {word_part} Two example sentences that use the word; synonyms/opposites only if natural. "
        f"illustration = the animated art motif that best fits the meaning, one of: {motifs}.",
        "",
        f"tech: Tech Word = {tech_subject}. expansion = full name or a 3-6 word subtitle. one_liner = what it is "
        "in one or two sentences. analogy = an everyday analogy. interview_line = one quotable sentence the reader "
        "could say in an interview. steps = 3-6 steps of a tiny step-by-step animation that explains how it "
        "works (label <= 3 words, caption <= 20 words); each step is about five seconds of animation." + labels,
        "",
        f"interview: one AI-engineer interview question on the topic '{t.name}', angle: {t.angle}. "
        f"{'Keep it approachable (this topic is coming back for practice). ' if t.revisit else ''}"
        "hint = a nudge, not the answer. model_answer = 3-6 crisp bullet points.",
        "",
        f"story: a fun read-aloud piece, theme: {theme}. It MUST use the word of the day at least once. "
        "Aim for 185 words: write 15-17 sentences of 10-13 words each. Fewer than 150 or more than 200 words is "
        "rejected. Use short sentences, no digits (write numbers as words), no lists. "
        "speak = the same text with the same sentences, written exactly as it should be spoken "
        "(numbers, symbols, abbreviations and acronyms spelled out). tricky_words = up to 6 harder words "
        "from the text, lowercase.",
        "",
        "comic: " + COMIC_PROMPT,
        "",
        f'flashback: paper #{p.paper.no} of the "100 Research Papers That Changed AI" series: '
        f'"{p.paper.title}" ({p.paper.year}). authors = the real author list (shorten with "et al." if more than four). '
        "paragraph = 70-110 words: the problem, the key idea, why it mattered. fun_fact = one true, surprising fact.",
        "",
        "headline = a playful front-page headline (max 14 words) teasing today's story and tech word. "
        "forecast = a funny weather-style forecast line about today's edition.",
    ]
    if wish and wish.placement == "feature":
        lines += ["", f'asked: a reader asked "{wish.text}". title = a catchy title; paragraphs = 2-3 short, '
                  "accurate, fun paragraphs answering it; fun_fact = one related fact."]
    else:
        lines += ["", "asked: null."]
    return "\n".join(lines)


def clues_prompt(words: list[tuple[str, str | None]]) -> str:
    rows = "\n".join(f'- "{w}"' + (f" (meaning: {m})" if m else "") for w, m in words)
    return (
        "For each word below write: clue (a short word-search clue, max 60 characters, without the word), "
        "meaning (plain English, max 15 words, without the word), sentence_a and sentence_b (two different, "
        "natural sentences that each use the exact word once, unchanged, not inside quotes). Keep the words in "
        "the same order and spelling.\n" + rows
    )


# ---------------------------------------------------------------- JSON schema helpers
def inline_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Resolve $ref/$defs (Ollama's structured output does not follow references) and drop titles."""
    defs = schema.get("$defs", {})

    def walk(n: Any) -> Any:
        if isinstance(n, dict):
            if "$ref" in n:
                return walk(defs[n["$ref"].rsplit("/", 1)[-1]])
            return {k: walk(v) for k, v in n.items()
                    if k != "$defs" and not (k == "title" and isinstance(v, str))}
        if isinstance(n, list):
            return [walk(x) for x in n]
        return n

    return walk(schema)


def skeleton(schema: dict[str, Any]) -> Any:
    """A compact example object showing every key, so the model uses exactly these names."""
    if "anyOf" in schema:
        opts = [o for o in schema["anyOf"] if o.get("type") != "null"]
        return skeleton(opts[0]) if opts else None
    t = schema.get("type")
    if t == "object":
        return {k: skeleton(v) for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [skeleton(schema.get("items", {}))]
    if t == "integer":
        return 0
    if t == "number":
        return 0.0
    if t == "boolean":
        return False
    if "enum" in schema:
        return "|".join(map(str, schema["enum"]))
    return schema.get("description", "...")[:60] if schema.get("description") else "..."


# ---------------------------------------------------------------- model calls with one retry
@dataclass
class Attempts:
    log: list[str] = field(default_factory=list)


def _ask(
    out: type[T], user: str, *, purpose: str, temperature: float, max_tokens: int, day: date,
    store: Store | None, models: list[str], check: Callable[[T], None], attempts: Attempts,
    transport: llm.Transport | None = None, prepare: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    tries: int = 2,
) -> tuple[T, str]:
    """Up to `tries` calls, cycling through the models, each retry with the last validation error fed back."""
    schema = inline_schema(out.model_json_schema())
    shape = json.dumps(skeleton(schema), ensure_ascii=False)
    user = (f"{user}\n\nReturn exactly this JSON shape (same keys, no others; replace the placeholder values; "
            f"arrays may have more items):\n{shape}")
    err = None
    for model in (models[i % len(models)] for i in range(tries if len(models) > 1 else 1)):
        prompt = user if err is None else f"{user}\n\nA previous attempt was rejected: {err}\nFix that."
        try:
            reply = llm.chat_json(model=model, system=SYSTEM, user=prompt, schema=schema, temperature=temperature,
                                  max_tokens=max_tokens, purpose=purpose, edition_date=day, store=store,
                                  transport=transport)
        except llm.LLMError as e:
            err = str(e)[:300]
            attempts.log.append(f"{purpose}/{model}: {err}")
            continue
        try:
            data = parse_json(reply.content)
            obj = out.model_validate(prepare(data) if prepare else data)
            check(obj)
            return obj, model
        except (ValidationError, ValueError) as e:
            llm.drop_cache(reply)
            err = _short_error(e)
            attempts.log.append(f"{purpose}/{model}: invalid output: {err}")
    raise GenerationError(f"{purpose}: no valid output after retry ({err})")


def parse_json(text: str) -> dict[str, Any]:
    """The JSON object in a reply (tolerates ```json fences or a short preamble)."""
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t)
    try:
        data = json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise ValueError(f"reply is not JSON (starts with {text[:40]!r})") from None
        try:
            data = json.loads(t[a : b + 1])
        except ValueError as e:
            raise ValueError(f"reply is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise ValueError("reply must be a JSON object")
    return data


def _short_error(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:4])[:400]
    return str(e)[:400]


# ---------------------------------------------------------------- assembling
def labels_ok(tokens: list[str]) -> bool:
    return 3 <= len(tokens) <= 8 and all(0 < len(t.strip()) <= 18 for t in tokens)


def tech_animation(p: Picks) -> str:
    """The Tech Word animation is chosen in code: the topic's scene, or a keyword match for a wish."""
    if p.wish and p.wish.placement == "tech_word":
        return scenes.scene_for(p.wish.text)
    return p.topic.animation if p.topic.animation in scenes.ANIMATIONS else "steps"


def _masthead(p: Picks, headline: str, forecast: str) -> dict[str, Any]:
    return {"edition_no": p.edition_no, "streak": p.streak, "best_streak": max(p.best_streak, p.streak),
            "yesterday": p.yesterday, "tagline": TAGLINE, "forecast": forecast, "headline": headline}


def _flashback(p: Picks, authors: str, paragraph: str, fun_fact: str) -> dict[str, Any]:
    return {"series_no": p.paper.no, "paper": p.paper.title, "authors": authors, "year": p.paper.year,
            "paragraph": paragraph, "link": p.paper.link, "fun_fact": fun_fact}


def _check_writer(p: Picks) -> Callable[[WriterOut], None]:
    def check(w: WriterOut) -> None:
        word = p.word.word if p.word else w.word.word
        if p.word and w.word.word.strip().lower() != p.word.word.lower():
            raise ValueError(f'word must be exactly "{p.word.word}"')
        if not p.word:
            if not is_puzzle_word(word) or word.lower() in {k.lower() for k in p.known_words}:
                raise ValueError("new word must be letters only, 3-14 long, and not already in the word bank")
        if not uses_word(w.story.text, word) and word.lower() not in w.story.text.lower():
            raise ValueError(f'story must use the word "{word}"')
        n = len(w.story.text.split())
        lo, hi = STORY_WORDS
        if not lo <= n <= hi:
            raise ValueError(f"story text must be {lo}-{hi} words, got {n}")
        if p.wish and p.wish.placement == "feature" and not w.asked:
            raise ValueError("asked is required (a reader asked a question)")
    return check


def _prepare_writer(p: Picks) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def prep(d: dict[str, Any]) -> dict[str, Any]:
        if not (p.wish and p.wish.placement == "feature"):
            d["asked"] = None  # models sometimes fill the optional block anyway
        for (section, key), most in TRIM.items():
            part = d.get(section)
            if isinstance(part, dict) and isinstance(part.get(key), list):
                part[key] = part[key][:most]
        return d
    return prep


def _check_clues(words: list[str]) -> Callable[[CluesOut], None]:
    def check(c: CluesOut) -> None:
        got = [x.word.strip().lower() for x in c.words]
        if got != [w.lower() for w in words]:
            raise ValueError(f"words must be exactly, in order: {words}")
        for x in c.words:
            for s in (x.sentence_a, x.sentence_b):
                if not uses_word(s, x.word):
                    raise ValueError(f'sentence for "{x.word}" must contain the exact word: {s!r}')
            if uses_word(x.clue, x.word):
                raise ValueError(f'clue for "{x.word}" must not contain the word')
    return check


def assemble(p: Picks, w: WriterOut, clues: CluesOut) -> Edition:
    word = p.word.word if p.word else w.word.word.strip()
    wd = w.word.model_dump()
    wd.update(word=word, source=p.word.source if p.word else "new", overdue_days=p.word.overdue_days if p.word else 0,
              illustration=w.word.illustration or scenes.motif_for(word, w.word.meaning))
    anim = tech_animation(p)
    if scenes.needs_labels(anim) and not labels_ok(w.tech.tokens):
        anim = "steps"  # never lose an edition over animation labels: fall back to the generic step-through
    term = p.wish.text if p.wish and p.wish.placement == "tech_word" else p.topic.term
    tech = {
        "term": _title_term(term), "expansion": w.tech.expansion, "one_liner": w.tech.one_liner,
        "analogy": w.tech.analogy, "interview_line": w.tech.interview_line,
        "animation": anim, "tokens": [t.strip() for t in w.tech.tokens] if scenes.needs_labels(anim) else [],
        "steps": [s.model_dump() for s in w.tech.steps], "facts": w.tech.facts,
    }
    story = w.story.model_dump()
    story["kind"] = "news" if p.theme == "AI news" and not (p.wish and p.wish.placement == "story") else "story"
    story["tricky_words"] = [t.lower() for t in story["tricky_words"]]
    by_word = {c.word.lower(): c for c in clues.words}
    pws = [PuzzleWord(c.word.strip(), c.clue, c.meaning.rstrip("."), c.sentence_a, c.sentence_b) for c in clues.words]
    main_pw = next(x for x in pws if x.word.lower() == word.lower())
    puzzle = build_puzzle(main_pw, [x for x in pws if x is not main_pw], seed=p.day.isoformat())
    asked = None
    if p.wish:
        asked = {"wish": p.wish.text, "placement": p.wish.placement}
        if p.wish.placement == "feature" and w.asked:
            asked.update(w.asked.model_dump())
    raw = {
        "date": p.day.isoformat(), "kind": "regular",
        "masthead": _masthead(p, w.headline, w.forecast),
        "word_wall": wd, "tech_word": tech,
        "interview": {"topic": p.topic.name, "difficulty": "easy" if p.topic.revisit else "medium",
                      **w.interview.model_dump()},
        "read_aloud": story, "puzzle": puzzle, "comic": w.comic.model_dump(),
        "flashback": _flashback(p, w.flashback.authors, w.flashback.paragraph, w.flashback.fun_fact),
        "asked": asked, "curiosity": {"queued": p.queued_after},
    }
    del by_word
    try:
        return Edition.model_validate(raw)
    except ValidationError as e:
        raise ValueError(_short_error(e)) from None


def _title_term(term: str) -> str:
    term = term.strip().rstrip("?")
    return term if len(term) <= 40 else term[:40].rsplit(" ", 1)[0] + "…"


# ---------------------------------------------------------------- lite edition (no model)
def _lite_pw(w: WordPick) -> PuzzleWord:
    meaning = _clean_meaning(w.meaning) or f"a word from your word bank: {w.word}"
    meaning = meaning.split(":", 1)[1].strip() if re.match(r"^[A-Z ]+[a-z ]*:", meaning) and len(meaning.split(":", 1)[1]) > 10 else meaning
    short = re.split(r"(?<=[.;])\s", meaning)[0].rstrip(".;")
    ex = w.example or ""
    ex = re.sub(r"\s*\(Nadeem's own\)", "", ex).strip()
    sent = ex if ex and uses_word(ex, w.word) else f"Today I used the word {w.word} in a sentence."
    clue = short if len(short) <= 70 else short[:67].rsplit(" ", 1)[0] + "…"
    return PuzzleWord(w.word, clue, short, sent, sent)


def lite_edition(st: Store, p: Picks, reason: str) -> Edition:
    """Deterministic fallback built only from DB data: word wall, puzzles, paper flashback."""
    main = p.word
    pool = [x for x in p.puzzle_words if x.meaning]
    if main is None or not main.meaning:
        if not pool:
            raise GenerationError(f"lite fallback impossible: no word-bank words with meanings ({reason})")
        main, pool = pool[0], pool[1:]
    if len(pool) < 3:
        extra = st.all("SELECT id, word, source, due_date, meaning, example FROM words WHERE kind = 'english' "
                       "AND meaning IS NOT NULL ORDER BY id LIMIT 30")
        names = {main.word} | {x.word for x in pool}
        pool += [picker._wp(r, p.day) for r in extra if r["word"] not in names and is_puzzle_word(r["word"])][: 3 - len(pool)]
    mpw = _lite_pw(main)
    puzzle = build_puzzle(mpw, [_lite_pw(x) for x in pool[:4]], seed=p.day.isoformat())
    ex2 = f"Try it today: use “{main.word}” once while you talk or write."
    raw = {
        "date": p.day.isoformat(), "kind": "lite",
        "masthead": _masthead(p, f"Lite edition: “{main.word}”, puzzles and a paper flashback",
                              "Light reading today, with a strong chance of puzzles"),
        "word_wall": {
            "word": main.word, "part_of_speech": "word", "ipa": "", "say_it": main.word,
            "meaning": _clean_meaning(main.meaning) or mpw.meaning, "hinglish_hint": "Apne word bank se: isko aaj ek baar zaroor use karo.",
            "examples": [mpw.sentence_a, ex2], "illustration": scenes.motif_for(main.word, main.meaning or ""), "source": main.source,
            "overdue_days": main.overdue_days, "sentence_prompt": f"Write one sentence about your day using “{main.word}”.",
        },
        "puzzle": puzzle,
        "flashback": _flashback(
            p, "See the paper folder",
            f"Paper #{p.paper.no} in your series: {p.paper.title} ({p.paper.year}). Open its folder for the "
            "five-minute README, the from-scratch notebook and the interview Q&A.",
            "Every notebook in the series was run end to end on Kaggle before it was published.",
        ),
        "curiosity": {"queued": p.queued_after},
    }
    return Edition.model_validate(raw)


# ---------------------------------------------------------------- persistence
def _save(st: Store, ed: Edition, p: Picks, model: str | None, token_hash: str | None, force: bool) -> int:
    day = ed.date.isoformat()
    old = st.one("SELECT id FROM editions WHERE edition_date = ?", (day,))
    if old:
        if not force:
            raise GenerationError(f"edition {day} already exists (use --force to regenerate)")
        if st.val("SELECT COUNT(*) FROM responses WHERE edition_id = ?", (old["id"],)):
            raise GenerationError(f"edition {day} already has responses; refusing to regenerate it")
        st.run("UPDATE wishes SET status = 'queued', used_in_edition = NULL WHERE used_in_edition = ?", (old["id"],))
        st.run("DELETE FROM editions WHERE id = ?", (old["id"],))
    word_ids: dict[str, int] = {}
    if ed.word_wall.source == "new":
        row = st.one("SELECT id FROM words WHERE word = ? AND kind = 'english'", (ed.word_wall.word,))
        word_ids[ed.word_wall.word.lower()] = row["id"] if row else st.insert(
            "INSERT INTO words (word, kind, meaning, hinglish_hint, example, source, due_date, added_on) "
            "VALUES (?, 'english', ?, ?, ?, 'new', ?, ?)",
            (ed.word_wall.word, ed.word_wall.meaning, ed.word_wall.hinglish_hint, ed.word_wall.examples[0],
             (ed.date + timedelta(days=1)).isoformat(), day),
        )
    for wp in ([p.word] if p.word else []) + p.puzzle_words:
        if wp.id:
            word_ids[wp.word.lower()] = wp.id
    jp = st.json_param()
    eid = st.insert(
        f"INSERT INTO editions (edition_date, edition_no, kind, status, content, content_model, link_token_hash) "
        f"VALUES (?, ?, ?, 'draft', {jp}, ?, ?)",
        (day, ed.masthead.edition_no, ed.kind, ed.model_dump_json(exclude_none=True), model, token_hash),
    )

    def item(section: str, pos: int, kind: str, payload: dict[str, Any], word: str | None = None) -> None:
        st.run(
            f"INSERT INTO items (edition_id, section, position, kind, word_id, payload) VALUES (?, ?, ?, ?, ?, {jp})",
            (eid, section, pos, kind, word_ids.get(word.lower()) if word else None, json.dumps(payload)),
        )

    item("word_wall", 0, "word", {"word": ed.word_wall.word, "source": ed.word_wall.source}, ed.word_wall.word)
    for i, ws in enumerate(ed.puzzle.word_search):
        item("puzzle", i, "word_search", {"word": ws.word}, ws.word)
    item("flashback", 0, "paper", {"series_no": ed.flashback.series_no, "folder": p.paper.folder})
    if ed.kind != "lite":
        wish_tech = bool(ed.asked and ed.asked.placement == "tech_word")
        item("tech_word", 0, "term", {"topic": p.topic.id, "term": None if wish_tech else p.topic.term,
                                      "wish_id": p.wish.id if wish_tech and p.wish else None})
        item("interview", 0, "question", {"topic": p.topic.id, "angle": p.topic.angle, "revisit": p.topic.revisit})
        item("read_aloud", 0, "story", {"theme": p.theme})
        item("comic", 0, "strip", {})
        if p.wish:
            st.run("UPDATE wishes SET status = 'used', used_in_edition = ? WHERE id = ?", (eid, p.wish.id))
    return eid


def _token_hash() -> str | None:
    from .auth import edition_token

    tok = edition_token()
    return hashlib.sha256(tok.encode()).hexdigest() if tok else None


# ---------------------------------------------------------------- entry point
@dataclass
class Result:
    edition: Edition
    path: Any
    model: str | None
    attempts: list[str]
    usage: dict[str, Any]


def generate(
    day: date, *, store: Store | None = None, force: bool = False, lite: bool = False,
    transport: llm.Transport | None = None, write_file: bool = True,
) -> Result:
    st = store or Store.open()
    cfg = load_config().get("llm", {})
    models = list(cfg.get("content_models") or ["deepseek-v4.1-flash", "kimi-k3"])
    old = st.one("SELECT id FROM editions WHERE edition_date = ?", (day.isoformat(),))
    if old:
        if not force:
            raise GenerationError(f"edition {day} already exists (use --force to regenerate)")
        if st.val("SELECT COUNT(*) FROM responses WHERE edition_id = ?", (old["id"],)):
            raise GenerationError(f"edition {day} already has responses; refusing to regenerate it")
        # give its wish back to the queue first, so the picker sees the same state as the first run
        st.run("UPDATE wishes SET status = 'queued', used_in_edition = NULL WHERE used_in_edition = ?", (old["id"],))
        st.commit()
    p = picker.pick(st, day)
    attempts = Attempts()
    model = None
    ed: Edition | None = None
    if not lite:
        try:
            w, model = _ask(WriterOut, writer_prompt(p), purpose="writer", temperature=float(cfg.get("writer_temperature", 0.4)),
                            max_tokens=int(cfg.get("writer_max_tokens", 6000)), day=day, store=st, models=models,
                            check=_check_writer(p), attempts=attempts, transport=transport,
                            prepare=_prepare_writer(p), tries=WRITER_TRIES)
            main = p.word.word if p.word else w.word.word.strip()
            words = [main] + [x.word for x in p.puzzle_words if x.word.lower() != main.lower()][:4]
            meanings = {x.word: _clean_meaning(x.meaning) for x in p.puzzle_words}
            meanings[main] = w.word.meaning
            c, _ = _ask(CluesOut, clues_prompt([(x, meanings.get(x)) for x in words]), purpose="clues",
                        temperature=0.0, max_tokens=int(cfg.get("clues_max_tokens", 2000)), day=day, store=st,
                        models=[model] + [m for m in models if m != model], check=_check_clues(words),
                        attempts=attempts, transport=transport)
            ed = assemble(p, w, c)
            try:  # tap-a-word meanings for the Read-Aloud story; never worth losing the edition over
                from . import glossary

                ed = glossary.with_glossary(ed, glossary.make(
                    ed, day=day, store=st, models=[model] + [m for m in models if m != model],
                    attempts=attempts, transport=transport))
            except (GenerationError, ValueError) as e:
                attempts.log.append(f"glossary skipped: {e}")
        except (GenerationError, ValueError, StopIteration) as e:
            attempts.log.append(f"falling back to lite: {e}")
            ed = None
    if ed is None:
        if p.wish:  # keep the wish queued for a full edition
            p.queued_after += 1
            p.wish = None
        ed = lite_edition(st, p, "; ".join(attempts.log) or "lite requested")
        model = None
    try:
        _save(st, ed, p, model, _token_hash(), force)
        st.commit()
    except Exception:
        st.rollback()
        raise
    path = None
    if write_file:
        path = CONTENT_DIR / f"{day.isoformat()}.json"
        path.write_text(json.dumps(ed.model_dump(mode="json", exclude_none=True), indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
    return Result(ed, path, model, attempts.log, llm.usage(st, day))


def mark_published(st: Store, day: date) -> None:
    st.run("UPDATE editions SET status = 'published', published_at = CURRENT_TIMESTAMP WHERE edition_date = ?",
           (day.isoformat(),))
    st.commit()
