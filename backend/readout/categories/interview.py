"""Interview question: one AI engineering question; the reader writes an answer and a small model marks it."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field

from .. import grading
from ..schema import Strict
from ..speech import spoken
from .base import AnswerError, Category, Ctx, Marked, MarkOpts
from .tech_word import interleaved, topics

MIN_WORDS, MAX_CHARS = 15, 3000


class Draft(Strict):
    question: str = Field(max_length=320)
    difficulty: Literal["easy", "medium", "hard"]
    hint: str = Field(max_length=240, description="a nudge, not the answer")
    model_answer: list[str] = Field(min_length=3, max_length=5, description="key points, one short sentence each")


class Content(Strict):
    angle: str
    topic: str
    question: str
    difficulty: Literal["easy", "medium", "hard"]
    hint: str
    model_answer: list[str]


class Help(Strict):
    question: str = Field(max_length=400)
    hint: str = Field(max_length=300)


class Interview(Category[Content]):
    key, name, scored = "interview", "Interview question", True
    draft, content, help = Draft, Content, Help
    parts = {"answer": 10}
    judge = (
        "One AI engineering interview question with a hint and the key points of a good answer. accuracy: the key points are "
        "technically right, answer the question, and miss nothing essential. level: a working adult who is still learning "
        "English understands the question at first reading. fun: a real situation a person can picture, not a textbook question."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=s) for i, s in enumerate((
        "debug a RAG bot that gives confident wrong answers",
        "when to fine-tune vs prompt vs RAG, with a concrete example",
        "how to stop prompt injection from tool outputs",
        "temperature 0 still gives different answers: why",
        "cut LLM cost by half without hurting quality")))

    def subjects(self) -> tuple[str, ...]:
        return tuple(interleaved([t["angles"] for t in topics()]))

    def _area(self, angle: str) -> str:
        return next(t["name"] for t in topics() if angle in t["angles"])

    def prompt(self, ctx: Ctx) -> str:
        return (
            f"Write one AI engineer interview question. Area: {self._area(ctx.subject)}. Angle: {ctx.subject}.\n"
            "question = one realistic situation, then one clear question, at most 45 words in short, simple sentences. Explain "
            "any abbreviation once.\nhint = a nudge toward the first step, at most 25 words, without giving the answer.\n"
            "model_answer = 3-5 key points a strong candidate would say, each one short sentence with the reason, not just a "
            "keyword. Only say what is generally accepted; never invent numbers."
        )

    def prepare(self, data: dict[str, Any]) -> dict[str, Any]:
        if isinstance(data.get("model_answer"), list):
            data["model_answer"] = data["model_answer"][:5]
        return data

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        if "?" not in draft.question:
            raise ValueError("question must end with one clear question")
        if any(not 15 <= len(p.strip()) <= 260 for p in draft.model_answer):
            raise ValueError("each point of model_answer must be one full, short sentence")
        return Content(**draft.model_dump(), angle=ctx.subject, topic=self._area(ctx.subject))

    def public(self, content: Content, day: date) -> dict[str, Any]:
        """Without the model answer: it comes back with the reader's own marked answer."""
        return content.model_dump(mode="json", exclude={"model_answer", "angle"})

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        if old and old["grader"] != "rules":  # one try: the model answer has been shown
            return Marked(**old)
        text = str((answer if isinstance(answer, dict) else {}).get("text") or "").strip()
        if old:
            text = old["answer"]["text"]  # only the marking is repeated
        if len(text.split()) < MIN_WORDS:
            raise AnswerError(f"Write at least {MIN_WORDS} words first.")
        if len(text) > MAX_CHARS:
            raise AnswerError(f"Keep the answer under {MAX_CHARS} characters.")
        opts.charge()
        g = grading.grade_interview(content.question, content.model_answer, text, day=opts.day, store=opts.store)
        stars = int(g.data["score"])
        return Marked({"text": text}, round(self.parts[part] * stars / 5, 1), None,
                      {"stars": stars, "missed": g.data["missed"], "nice": g.data["nice"], "model_answer": content.model_answer},
                      g.model)

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.angle, None

    def speech(self, content: Content):
        return None, {"ivQuestion": (spoken(content.question), None)}

    def help_prompt(self, content: Content) -> str:
        return (f"Interview question: {content.question}\nHint: {content.hint}\n\n"
                "question = the same question, said naturally, so the reader is sure what is being asked.\n"
                "hint = the same hint. Give nothing more away than the English does.\n"
                "Keep technical words people say in English in English.")

    def spoil(self, content: Content) -> Content:
        return content.model_copy(update={"model_answer": [
            "Restart the computer, because that fixes most machine learning problems.",
            "Delete all the training data so the model has less to remember.",
            "Tell the users that the model is always right and close the ticket."]})


CATEGORY = Interview()
