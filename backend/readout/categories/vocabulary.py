"""Vocabulary: one useful everyday word. The reader answers by writing a sentence with it."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field

from .. import grading, scenes
from ..puzzles import uses_word
from ..schema import Strict
from ..speech import spoken
from ..tts import SLOW_TEMPO
from .base import AnswerError, Category, Ctx, Marked, MarkOpts


class Content(Strict):
    word: str
    part_of_speech: str = Field(max_length=20)
    ipa: str
    say_it: str = Field(max_length=40, description="simple respelling like KAN-did")
    meaning: str = Field(max_length=140, description="plain meaning, at most 15 words, without the word itself")
    examples: list[str] = Field(min_length=2, max_length=2)
    synonyms: list[str] = Field(default=[], max_length=4)
    opposites: list[str] = Field(default=[], max_length=3)
    sentence_prompt: str = Field(max_length=200, description="a fun prompt asking the reader to write their own sentence with the word")
    illustration: Literal[scenes.MOTIFS] = "magnifier"


class Help(Strict):
    meaning: str = Field(max_length=200)
    hint: str = Field(max_length=240)
    examples: list[str] = Field(min_length=2, max_length=2)


class Vocabulary(Category[Content]):
    key, name, scored = "vocabulary", "Word of the day", True
    parts = {"sentence": 10.0}
    draft = content = Content
    help = Help
    judge = (
        "One vocabulary word. accuracy: the meaning, part of speech, IPA and respelling are right for the word, both "
        "examples use it correctly and naturally in the sense given, synonyms and opposites really fit that sense. "
        "level: the meaning and examples are easier than the word itself. fun: the examples are vivid and the "
        "sentence prompt makes you want to answer. Ignore the illustration field."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), w) for i, w in enumerate(("reluctant", "mend", "candid", "gossip", "shallow")))

    def prompt(self, ctx: Ctx) -> str:
        motifs = "; ".join(f"{k} ({v})" for k, v in scenes.MOTIF_HINTS.items())
        return (
            f'Teach the English word "{ctx.word}". Keep "word" exactly "{ctx.word}". Teach only its most useful '
            "everyday sense.\n"
            "part_of_speech = one word for that sense. ipa = standard IPA between slashes. "
            "say_it = a simple respelling with the stressed part in capitals.\n"
            "meaning = plain English, at most 15 words, simpler than the word, without using the word.\n"
            f'examples = two different sentences, at most 16 words each, that contain "{ctx.word}" exactly as '
            "spelled (never another form such as -ed, -s or -ing), in the same sense and the same part of speech. Each shows a small real-life scene from which a reader could guess the meaning.\n"
            "synonyms (up to 4) and opposites (up to 3) = common, easy words that could replace the word in both of "
            "your examples (or mean the opposite there). Two exact ones are better than four loose ones.\n"
            "sentence_prompt = one playful question about the reader's own life that they answer with a sentence "
            "using the word.\n"
            f"illustration = the motif that best fits the meaning: {motifs}."
        )

    def prepare(self, data: dict[str, Any]) -> dict[str, Any]:
        for k, most in (("synonyms", 4), ("opposites", 3)):
            if isinstance(data.get(k), list):
                data[k] = data[k][:most]
        if data.get("illustration") not in scenes.MOTIFS:
            data["illustration"] = scenes.motif_for(str(data.get("word")), str(data.get("meaning")))
        return data

    def build(self, draft: Content, ctx: Ctx) -> Content:
        if draft.word.strip().lower() != ctx.word:
            raise ValueError(f'word must be exactly "{ctx.word}"')
        for ex in draft.examples:
            if not uses_word(ex, ctx.word):
                raise ValueError(f'each example must contain the exact word "{ctx.word}": {ex!r}')
        if uses_word(draft.meaning, ctx.word):
            raise ValueError(f'meaning must not contain "{ctx.word}"')
        return draft.model_copy(update={"word": ctx.word})

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        text = " ".join(str((answer if isinstance(answer, dict) else {}).get("text") or "").split())
        if len(text.split()) < 3:
            raise AnswerError("Write a full sentence first.")
        if len(text) > 400:
            raise AnswerError("Keep the sentence under 400 characters.")
        if old and old["answer"].get("text") == text and old["grader"] != "rules":  # same again: no new model call
            return Marked(**old)
        opts.charge()
        g = grading.grade_sentence(content.word, content.meaning, text, day=opts.day, store=opts.store)
        top = max(grading.SENTENCE_POINTS.values())
        return Marked({"text": text}, round(self.parts[part] * g.data["points"] / top, 1), g.data["result"],
                      {"feedback": g.data["feedback"], "better": g.data.get("better")}, g.model)

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.word, None

    def speech(self, content: Content):
        clips: dict[str, tuple[str, float | None]] = {
            "word": (f"{spoken(content.word)}.", None), "wordSlow": (f"{spoken(content.word)}.", SLOW_TEMPO)}
        clips.update({f"ex{i}": (spoken(ex), None) for i, ex in enumerate(content.examples)})
        return None, clips

    def help_prompt(self, content: Content) -> str:
        return (
            f'Word: "{content.word}" ({content.part_of_speech}): {content.meaning}\n'
            f"Example 1: {content.examples[0]}\nExample 2: {content.examples[1]}\n\n"
            "meaning = what the word means here, the way a friend would say it, at most 15 words.\n"
            "hint = one line on when people use it, or how it differs from a word the reader may mix it up with. "
            "Only say what is true; no made-up word origins or sound-alike tricks.\n"
            "examples = the two examples said the way a native speaker would, same order. Say the idea of "
            f'"{content.word}" in very common words of that language; a short phrase is fine when no single word is common. '
            "Don't use the English word there."
        )

    def check_help(self, content: Content, help: Help) -> None:
        for i, x in enumerate(help.examples, 1):
            if uses_word(x, content.word):
                raise ValueError(f'example {i} still says "{content.word}": use the everyday word people say in that language')

    def spoil(self, content: Content) -> Content:
        return content.model_copy(update={
            "meaning": "a large wooden boat used for catching fish", "synonyms": ["ship", "canoe"],
            "examples": [f"We ate {content.word} soup on the fishing boat.", f"The {content.word} sailed to the island."]})


CATEGORY = Vocabulary()
