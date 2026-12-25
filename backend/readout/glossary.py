"""Read-Aloud glossary: what every story word means *in that story*, for the tap-a-word tooltip.

ONE strict-JSON model call per edition (temperature 0), made at generation time right after the
story is written. It is never fatal: an edition without a glossary still plays each word's audio,
and the tooltip says the meaning isn't ready. `readout glossary` backfills older editions (DB row +
content JSON, like `readout animate`).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from . import llm
from .config import load_config
from .schema import Edition, GlossEntry, Strict
from .speech import story_words

MIN_COVERAGE = 0.95  # a few missing words are fine; the tooltip still plays the audio


class GlossItem(Strict):
    word: str
    pos: str = Field(max_length=20)
    meaning: str = Field(max_length=160)


class GlossOut(Strict):
    words: list[GlossItem]


def prompt(text: str, words: list[str]) -> str:
    rows = "\n".join(f"- {w}" for w in words)
    return (
        "A reader taps a word in the story below to see what it means. For EVERY word in the list give:\n"
        "word = the word exactly as listed; pos = its part of speech in the story (noun, verb, adjective, adverb, "
        "pronoun, preposition, conjunction, determiner, interjection, or proper noun); meaning = what it means "
        "HERE, in this story, in plain simple English (max 15 words), without using the word itself. For a name, "
        "say who or what it is in the story. If the word is part of a phrase there (gave up, one by one), "
        "explain the phrase. For small words like 'the' or 'of', say what job the word does.\n"
        "Keep the list order. Do not skip words.\n\nStory:\n" + text + "\n\nWords:\n" + rows
    )


def make(ed: Edition, *, day: date, store: Any = None, models: list[str] | None = None, attempts: Any = None,
         transport: llm.Transport | None = None) -> dict[str, GlossEntry]:
    """Glossary for the edition's story (raises GenerationError if no model gives a usable one)."""
    if ed.read_aloud is None:
        return {}
    return make_for_text(ed.read_aloud.text, day=day, store=store, models=models, attempts=attempts,
                         transport=transport)


def make_for_text(text: str, *, day: date, store: Any = None, models: list[str] | None = None, attempts: Any = None,
                  transport: llm.Transport | None = None) -> dict[str, GlossEntry]:
    from .generator import Attempts, _ask

    words = story_words(text)
    if models is None:
        cfg = load_config().get("llm", {})
        models = list(cfg.get("content_models") or ["deepseek-v4.1-flash", "kimi-k3"])

    def check(o: GlossOut) -> None:
        got = {x.word.strip().lower() for x in o.words if x.meaning.strip()}
        missing = [w for w in words if w not in got]
        if len(missing) > len(words) * (1 - MIN_COVERAGE):
            raise ValueError(f"meanings are missing for: {missing[:20]}")

    out, _ = _ask(GlossOut, prompt(text, list(words.values())), purpose="glossary", temperature=0.0,
                  max_tokens=int(load_config().get("llm", {}).get("glossary_max_tokens", 7000)), day=day,
                  store=store, models=models, check=check, attempts=attempts or Attempts(), transport=transport)
    gloss: dict[str, GlossEntry] = {}
    for x in out.words:
        k = x.word.strip().lower()
        if k in words and k not in gloss and x.meaning.strip():
            gloss[k] = GlossEntry(pos=x.pos.strip().lower() or "word", meaning=x.meaning.strip())
    return gloss


def with_glossary(ed: Edition, gloss: dict[str, GlossEntry]) -> Edition:
    d = ed.model_dump(mode="json", exclude_none=True)
    d["read_aloud"]["glossary"] = {k: v.model_dump() for k, v in gloss.items()}
    return Edition.model_validate(d)
