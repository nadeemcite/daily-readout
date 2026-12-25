"""Marking shared by the categories with tap-to-answer questions."""

from __future__ import annotations

from typing import Any

from .base import AnswerError, Marked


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
