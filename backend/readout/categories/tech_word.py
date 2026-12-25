"""Tech word: one idea from AI engineering, a small animation, and a two-question check marked by code."""

from __future__ import annotations

import hashlib
import random
from datetime import date
from functools import lru_cache
from typing import Any

import yaml
from pydantic import Field

from .. import ROOT, scenes
from ..schema import MCQ, Strict, TechStep
from ..speech import spoken
from .base import Category, Ctx, Marked, MarkOpts
from .marking import mark_picks

TOPICS_FILE = ROOT / "topics.yaml"


@lru_cache(maxsize=1)
def topics() -> list[dict[str, Any]]:
    return yaml.safe_load(TOPICS_FILE.read_text(encoding="utf-8"))["topics"]


def interleaved(lists: list[list[Any]]) -> list[Any]:
    """First of every list, then second of every list, ...: neighbours come from different topics."""
    return [x[i] for i in range(max(map(len, lists))) for x in lists if i < len(x)]


def _topic_of(term: str) -> dict[str, Any]:
    return next(t for t in topics() if any(x["term"] == term for x in t["terms"]))


def animation_for(term: str) -> str:
    """The term's own animation, else its topic's scene."""
    topic = _topic_of(term)
    own = next(x for x in topic["terms"] if x["term"] == term).get("animation")
    return own or topic.get("scene") or "steps"


class Question(Strict):
    q: str = Field(max_length=200)
    right: str = Field(max_length=120)
    wrong: list[str] = Field(min_length=2, max_length=3, description="clearly wrong options, about as long as the right one")
    why: str = Field(max_length=220, description="why the right one is right, without naming option letters or numbers")


class Draft(Strict):
    expansion: str = Field(max_length=80, description="full name, or a 3-6 word subtitle")
    one_liner: str = Field(max_length=300, description="what it is, in one or two sentences")
    analogy: str = Field(max_length=300)
    in_a_sentence: str = Field(max_length=220, description="one natural sentence people say at work, using the term")
    labels: list[str] = Field(default=[], max_length=8)
    steps: list[TechStep] = Field(min_length=3, max_length=5)
    questions: list[Question] = Field(min_length=2, max_length=2)


class Content(Strict):
    term: str
    topic: str
    expansion: str
    one_liner: str
    analogy: str
    in_a_sentence: str
    animation: str
    labels: list[str]
    steps: list[TechStep]
    quiz: list[MCQ]


class Help(Strict):
    meaning: str = Field(max_length=300)
    analogy: str = Field(max_length=300)


class TechWord(Category[Content]):
    key, name, scored = "tech_word", "Tech word", True
    draft, content, help = Draft, Content, Help
    parts = {"quiz": 10}
    judge = (
        "One AI engineering term explained to a working adult who is still learning English. accuracy: every statement is "
        "technically right, the steps happen in that order, and each question has exactly one right answer. level: short, "
        "plain sentences; any other technical word is explained. fun: the analogy is vivid and really fits."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=t) for i, t in enumerate(
        ("KV Cache", "Embedding", "LoRA", "Tool Calling", "Temperature")))

    def subjects(self) -> tuple[str, ...]:
        return tuple(interleaved([[x["term"] for x in t["terms"]] for t in topics()]))

    def prompt(self, ctx: Ctx) -> str:
        anim = animation_for(ctx.subject)
        labels = (f"labels = the texts shown in the animation, each one or two short words, at most 16 characters with spaces: {scenes.SCENE_LABELS[anim]}."
                  if scenes.needs_labels(anim) else "labels = [].")
        if anim == "kv_cache":
            labels += ' For example ["The", "cat", "sat", "down"]; never names of parts of the cache.'
        return (
            f'Explain the tech term "{ctx.subject}" (area: {_topic_of(ctx.subject)["name"]}) to someone new to AI.\n'
            "one_liner = what it is and why people use it, at most 35 words. analogy = one everyday analogy that matches how "
            "it really works. in_a_sentence = something an engineer would say at work, with no other technical word in it.\n"
            "steps = 3-5 steps that show how it works, in order (label at most 3 words, caption at most 20 words).\n"
            f"{labels}\n"
            "questions = two questions that check understanding, answerable from your text alone, not trivia. Wrong options "
            "must be plausible but clearly wrong. Use short, simple sentences. Never invent numbers."
        )

    def prepare(self, data: dict[str, Any]) -> dict[str, Any]:
        for k, n in (("labels", 8), ("steps", 5), ("questions", 2)):
            if isinstance(data.get(k), list):
                data[k] = data[k][:n]
        return data

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        anim = animation_for(ctx.subject)
        labels = [x.strip() for x in draft.labels] if scenes.needs_labels(anim) else []
        if long := [x for x in labels if not 0 < len(x) <= 18]:
            raise ValueError(f"these labels are longer than 16 characters, shorten them: {long}")
        if scenes.needs_labels(anim) and len(labels) < 3:
            raise ValueError("labels must have 3-8 items")
        quiz = []
        for i, q in enumerate(draft.questions):
            options = [q.right.strip(), *(w.strip() for w in q.wrong)]
            if len({o.lower() for o in options}) != len(options):
                raise ValueError(f"the options of question {i + 1} must all be different")
            seed = int(hashlib.sha1(f"{ctx.subject}{ctx.day}{i}".encode()).hexdigest(), 16)
            random.Random(seed).shuffle(options)
            quiz.append(MCQ(q=q.q, options=options, answer=options.index(q.right.strip()), why=q.why))
        d = draft.model_dump(exclude={"questions", "labels"})
        return Content(**d, term=ctx.subject, topic=_topic_of(ctx.subject)["name"], animation=anim, labels=labels, quiz=quiz)

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        return mark_picks(content.quiz, answer, old, self.parts[part])

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.term, None

    def speech(self, content: Content):
        return None, {"techTerm": (f"{spoken(content.term)}.", None), "techLine": (spoken(content.one_liner), None)}

    def help_prompt(self, content: Content) -> str:
        return (f'Tech term: "{content.term}" ({content.expansion}).\nWhat it is: {content.one_liner}\n'
                f"Analogy: {content.analogy}\n\n"
                "meaning = what the term is and why it is useful, at most 30 words, the way a friend who is an engineer would "
                "say it. Keep technical words people say in English in English.\n"
                "analogy = the same analogy, retold naturally, at most 30 words.")

    def spoil(self, content: Content) -> Content:
        d = content.model_dump()
        for q in d["quiz"]:
            q["answer"] = (q["answer"] + 1) % len(q["options"])
        d["one_liner"] = f"{content.term} is a kind of computer screen that makes text easier to read."
        return Content.model_validate(d)


CATEGORY = TechWord()
