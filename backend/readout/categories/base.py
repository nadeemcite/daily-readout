"""What every category module provides. One file per category; nothing here knows about a specific one.

A category turns a Ctx (chosen by code) into `content` (English, shared by every user) with one model call,
then into `help` in a reader's language with a second, separate call. Its `cases` are its fixed eval inputs.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from ..schema import Strict

LANGS = {
    "hinglish": "Hinglish: everyday Hindi written in Roman letters, mixed with common English words, the way "
                "friends in India text each other. Never use Devanagari",
    "hindi": "simple, everyday spoken Hindi in Devanagari script. Avoid bookish or Sanskrit words; use the common English word "
             "in Devanagari when that is what people really say",
    "thai": "natural, everyday Thai in Thai script, friendly and neutral, without ครับ or ค่ะ",
}
SCRIPTS = {"hindi": r"[\u0900-\u097F]", "thai": r"[\u0E00-\u0E7F]"}
HINDI_WORDS = re.compile(r"\b(hai|hain|ho|hota|hoti|hona|ka|ki|ke|ko|se|mein|me|jo|jab|kisi|kuch|karna|karne|kar|"
                         r"nahi|bahut|matlab|wala|wali|yeh|ye|woh|wo|aur|ya|par|apna|apne|apni|tha|thi|raha|rahi|gaya)\b", re.I)
ENGLISH_WORDS = re.compile(r"\b(the|is|are|was|of|with|that|this|when|you|your|and|for|from)\b", re.I)

SYSTEM = (
    "You write one section of 'Daily Reader', a colorful daily page that teaches everyday English to adults around "
    "the world whose first language is not English. Voice: playful, warm and clear. Use simple, natural English. "
    "Talk to the reader as 'you'; never name or describe a real reader, and don't assume a country or job. "
    "Facts must be accurate. "
    "Reply with ONE JSON object that matches the given JSON schema exactly; no markdown, no extra keys."
)
HELP_SYSTEM = (
    "You help adults who are learning English by explaining it in their own language. Be accurate, short and "
    "natural, like a friendly bilingual teacher, not a dictionary or a word-for-word translation. "
    "Reply with ONE JSON object that matches the given JSON schema exactly; no markdown, no extra keys."
)


@dataclass(frozen=True)
class Ctx:
    """Everything code decides before a model is asked."""
    day: date
    word: str                       # the word of the day, from words.txt
    words: tuple[str, ...] = ()     # puzzle words: the word of the day + 4 others
    theme: str = ""                 # story theme
    recent: tuple[str, ...] = ()    # this category's recent titles, so jokes and stories don't repeat
    subject: str = ""               # the term, interview angle, paper or question, for categories that have subjects()


class WordHelp(Strict):
    word: str
    meaning: str


C = TypeVar("C", bound=BaseModel)


class AnswerError(ValueError):
    """An answer that cannot be marked; the message is shown to the reader."""


@dataclass
class Marked:
    """One marked answer. score is out of the category's points for that part."""
    answer: dict[str, Any]
    score: float
    result: str | None = None  # missed | close | correct, for the revision list
    feedback: dict[str, Any] | None = None
    grader: str | None = None


@dataclass
class MarkOpts:
    day: date
    store: Any = None
    charge: Callable[[], None] = lambda: None  # called right before a paid model call; raises when over the limit


class Category(Generic[C]):
    key: str
    name: str
    scored: bool
    draft: type[BaseModel]          # what the model writes
    content: type[C]                # what is stored
    help: type[BaseModel]
    judge: str                      # what the eval judge must look for
    cases: tuple[Ctx, ...]
    parts: dict[str, float] = {}    # what the reader answers -> points; 10 in total for a scored category

    # ---- the page
    def public(self, content: C, day: date) -> dict[str, Any]:
        """What the page gets."""
        return content.model_dump(mode="json", exclude_none=True)

    def mark(self, part: str, content: C, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        """Mark one answer. `old` is the stored one ({answer, score, result, feedback, grader}) or None."""
        raise AnswerError("nothing to answer here")

    # ---- the nightly job
    def subjects(self) -> tuple[str, ...]:
        """What it can be about, in order: code gives the least used one as ctx.subject. Empty: it follows the word."""
        return ()

    def prompt(self, ctx: Ctx) -> str:
        raise NotImplementedError

    def prepare(self, data: dict[str, Any]) -> dict[str, Any]:
        """Tidy raw model output before validation (trim lists that are one too long, ...)."""
        return data

    def build(self, draft: Any, ctx: Ctx) -> C:
        """Draft -> content. Raises ValueError with a message the model can act on."""
        raise NotImplementedError

    def finish(self, content: C, ask_opts: dict[str, Any]) -> C:
        """Optional extra step that may fail without losing the content."""
        return content

    def topic(self, content: C, ctx: Ctx) -> tuple[str, str | None]:
        """(topic, title) remembered in content_history."""
        raise NotImplementedError

    def speech(self, content: C) -> tuple[str | None, dict[str, tuple[str, float | None]]]:
        """(long track to read aloud, short clips) for Phonon."""
        return None, {}

    def review_view(self, content: C) -> str:
        """What the editor and the eval judge read."""
        return json.dumps(content.model_dump(mode="json"), ensure_ascii=False)

    def help_prompt(self, content: C) -> str:
        raise NotImplementedError

    def check_help(self, content: C, help: Any) -> None:
        pass

    def spoil(self, content: C) -> C:
        """A deliberately bad copy: the eval judge has to reject it, or its verdicts mean nothing."""
        raise NotImplementedError


def avoid(recent: tuple[str, ...]) -> str:
    return f" Make it clearly different from these recent ones: {'; '.join(recent)}." if recent else ""


def same_words(help_words: list[WordHelp], expected: list[str]) -> None:
    got = [w.word.strip().lower() for w in help_words]
    if got != [w.lower() for w in expected]:
        raise ValueError(f"words must be exactly, in this order: {expected}")


def _strings(v: Any, skip: tuple[str, ...] = ("word",)) -> list[str]:
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for k, x in v.items() if k not in skip for s in _strings(x, skip)]
    if isinstance(v, list):
        return [s for x in v for s in _strings(x, skip)]
    return []


QUOTED = re.compile(r"""["“'‘][^"“”'‘’]*[A-Za-z][^"“”'‘’]*["”'’]""")


def check_language(help: BaseModel, lang: str) -> None:
    """Every help text is really in that language's script. The English it quotes doesn't count."""
    for s in _strings(help.model_dump()):
        s = (QUOTED.sub("", s).strip(" .,:;।") or s) if lang in SCRIPTS else s
        letters = [c for c in s if c.isalpha() or re.match(r"[\u0900-\u097F\u0E00-\u0E7F]", c)]
        if not letters:
            raise ValueError("a help text is empty")
        if lang in SCRIPTS:
            share = sum(bool(re.match(SCRIPTS[lang], c)) for c in letters) / len(letters)
            if share < 0.5:
                raise ValueError(f"write this in {lang} script, not English: {s[:80]!r}")
        elif re.search(r"[\u0900-\u097F\u0E00-\u0E7F]", s):
            raise ValueError(f"Hinglish must use Roman letters only: {s[:80]!r}")
    if lang == "hinglish":
        plain = [s for s in _strings(help.model_dump()) if ENGLISH_WORDS.search(s) and not HINDI_WORDS.search(s)]
        if plain:
            raise ValueError(f"this is English, write it in Hinglish: {plain[0][:80]!r}")
