"""Story glossary: what every story word means *in that story*, for the tap-a-word tooltip. One model call per story."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from . import llm
from .config import load_config
from .modelcall import Attempts, ask
from .schema import GlossEntry, Strict
from .speech import story_words

SYSTEM = (
    "You write content for 'Daily Reader', a colorful kids-newspaper-style daily "
    "edition shared by many readers: adults (many from India) improving their English vocabulary and "
    "preparing for AI/ML engineering interviews. Talk to the reader as 'you'; never name, describe or "
    "invent a specific real reader. Voice: playful, warm, clear, simple English; Hinglish in Roman script "
    "where asked. Facts must be accurate; never invent numbers, dates or quotes you are unsure of. "
    "Reply with ONE JSON object that matches the given JSON schema exactly; no markdown, no extra keys."
)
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


def make_for_text(text: str, *, day: date, store: Any = None, models: list[str] | None = None, attempts: Any = None,
                  transport: llm.Transport | None = None) -> dict[str, GlossEntry]:
    words = story_words(text)
    if models is None:
        cfg = load_config().get("llm", {})
        models = list(cfg.get("content_models") or ["deepseek-v4.1-flash", "kimi-k3"])

    def check(o: GlossOut) -> None:
        got = {x.word.strip().lower() for x in o.words if x.meaning.strip()}
        missing = [w for w in words if w not in got]
        if len(missing) > len(words) * (1 - MIN_COVERAGE):
            raise ValueError(f"meanings are missing for: {missing[:20]}")

    out, _ = ask(GlossOut, prompt(text, list(words.values())), system=SYSTEM, purpose="glossary", temperature=0.0,
                  max_tokens=int(load_config().get("llm", {}).get("glossary_max_tokens", 7000)), day=day,
                  store=store, models=models, check=check, attempts=attempts or Attempts(), transport=transport)
    gloss: dict[str, GlossEntry] = {}
    for x in out.words:
        k = x.word.strip().lower()
        if k in words and k not in gloss and x.meaning.strip():
            gloss[k] = GlossEntry(pos=x.pos.strip().lower() or "word", meaning=x.meaning.strip())
    return gloss
