"""Questions with options, shared by the categories that have them: the model writes them, code shuffles and marks them."""

from __future__ import annotations

import hashlib
import random
from typing import Any

from pydantic import Field

from ..schema import MCQ, Strict
from .base import AnswerError, Marked


class Question(Strict):
    q: str = Field(max_length=200)
    right: str = Field(max_length=120)
    wrong: list[str] = Field(min_length=2, max_length=3, description="clearly wrong options, about as long as the right one")
    why: str = Field(max_length=220, description="why the right one is right, without naming option letters or numbers")


def shuffled(questions: list[Question], seed: str) -> list[MCQ]:
    """The model says which option is right; the order of the options is ours, and the same on every run."""
    quiz = []
    for i, q in enumerate(questions):
        options = [q.right.strip(), *(w.strip() for w in q.wrong)]
        if len({o.lower() for o in options}) != len(options):
            raise ValueError(f"the options of question {i + 1} must all be different")
        random.Random(int(hashlib.sha1(f"{seed}{i}".encode()).hexdigest(), 16)).shuffle(options)
        quiz.append(MCQ(q=q.q, options=options, answer=options.index(q.right.strip()), why=q.why))
    return quiz


def wrong_answers(quiz: list[MCQ]) -> list[dict[str, Any]]:
    """For spoiled copies: every marked answer is now a wrong one."""
    return [{**q.model_dump(), "answer": (q.answer + 1) % len(q.options)} for q in quiz]


def items(v: Any, kind: type) -> Any:
    if v is not None and (not isinstance(v, kind) or len(v) > 20):
        raise AnswerError("invalid answer")
    return v or kind()


def right(q: Any, v: int | str) -> bool:
    if hasattr(q, "wrong"):  # spot the wrong word
        return str(v).strip().lower() == q.wrong.lower()
    if q.type == "blank":
        return str(v).strip().lower() in [a.lower() for a in (q.answer, *q.accept)]
    return type(v) is int and v == q.answer


def mark_picks(questions: list[Any], answer: Any, old: dict[str, Any] | None, points: float) -> Marked:
    """{"picks": {question number: option number or word}}; the first pick for each question counts."""
    before, answer = (old or {}).get("answer") or {}, answer if isinstance(answer, dict) else {}
    picks: dict[str, Any] = {}
    for k, v in {**items(answer.get("picks"), dict), **before.get("picks", {})}.items():
        if str(k) not in map(str, range(len(questions))) or not isinstance(v, int | str) or len(str(v)) > 60:
            raise AnswerError("unknown question or answer")
        picks[str(k)] = v
    ok = {k: right(questions[int(k)], v) for k, v in picks.items()}
    return Marked({"picks": picks, "right": ok}, round(points * sum(ok.values()) / len(questions), 1))
