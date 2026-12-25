"""Puzzle page: word search, quick quiz, spot the wrong word. The model writes clues and sentences; code builds
the puzzles and holds the answers (readout.puzzles)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from pydantic import Field

from ..puzzles import PuzzleWord, build_puzzle, uses_word, word_search
from ..schema import Puzzle, Strict
from .base import AnswerError, Category, Ctx, Marked, MarkOpts, WordHelp, same_words


class Clue(Strict):
    word: str
    clue: str = Field(max_length=70, description="short word-search clue, without the word")
    meaning: str = Field(max_length=120, description="plain meaning, without the word")
    sentence_a: str = Field(description="sentence using the exact word once")
    sentence_b: str = Field(description="a different sentence using the exact word once")


class Draft(Strict):
    words: list[Clue] = Field(min_length=5, max_length=5)


class Content(Strict):
    words: list[Clue]
    puzzle: Puzzle


class Help(Strict):
    words: list[WordHelp]


class Puzzles(Category[Content]):
    key, name, scored = "puzzles", "Puzzle page", True
    parts = {"ws": 4.0, "quiz": 3.0, "spot": 3.0}
    draft, content, help = Draft, Content, Help
    judge = (
        "A puzzle page built from five words. accuracy: every clue and meaning is right for its word; each quiz "
        "question has exactly one right answer among its options and the marked answer is it; a fill-in-the-blank "
        "sentence fits its answer clearly better than the other four words; in 'spot the wrong word' the marked word "
        "is clearly wrong there and the fix is right. level: clues and sentences are simpler than the words. fun: "
        "clues make you think a little, sentences are lively."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), w[0], words=w) for i, w in enumerate((
        ("reluctant", "bargain", "clumsy", "mend", "gossip"),
        ("candid", "crave", "stingy", "fragile", "postpone"),
        ("wander", "soothe", "greedy", "vague", "persuade"),
        ("doubt", "share", "adapt", "cautious", "motivate"), ("shallow", "hurry", "tidy", "blame", "witty"))))

    def prompt(self, ctx: Ctx) -> str:
        return (
            "Write clues and sentences for a puzzle page. For each word, in the same order and spelling:\n"
            "clue = a short playful clue, at most 60 characters, without the word.\n"
            "meaning = plain English, at most 12 words, without the word.\n"
            "sentence_a, sentence_b = two different lively sentences, at most 16 words, each using the exact word once, "
            "not in quotes. The sentence will be shown with the word missing, so give enough context that only this "
            f"word fits and none of the other words in the list could: {', '.join(ctx.words)}."
        )

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        if [c.word.strip().lower() for c in draft.words] != list(ctx.words):
            raise ValueError(f"words must be exactly, in order: {list(ctx.words)}")
        for c in draft.words:
            for s in (c.sentence_a, c.sentence_b):
                if not uses_word(s, c.word):
                    raise ValueError(f'sentence for "{c.word}" must contain the exact word: {s!r}')
            if uses_word(c.clue, c.word) or uses_word(c.meaning, c.word):
                raise ValueError(f'clue and meaning for "{c.word}" must not contain the word')
        pw = [PuzzleWord(c.word.strip().lower(), c.clue, c.meaning.rstrip("."), c.sentence_a, c.sentence_b)
              for c in draft.words]
        puzzle = build_puzzle(pw[0], pw[1:], seed=ctx.day.isoformat())
        return Content(words=draft.words, puzzle=Puzzle.model_validate(puzzle))

    def _grid(self, content: Content, day: date) -> tuple[list[list[str]], list[str]]:
        p = content.puzzle
        grid, placed = word_search([w.word for w in p.word_search], p.grid_size, seed=day.isoformat())
        return grid, [w.word for w in placed]

    def public(self, content: Content, day: date) -> dict[str, Any]:
        grid, words = self._grid(content, day)
        return {**content.puzzle.model_dump(mode="json"), "grid": grid, "words": words}

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        """ws: {"found": [word]}. quiz, spot: {"picks": {question: option number or word}}; the first pick counts."""
        before, answer = (old or {}).get("answer") or {}, answer if isinstance(answer, dict) else {}
        points = self.parts[part]
        if part == "ws":
            words = self._grid(content, opts.day)[1]
            got = {str(w).strip().upper() for w in [*before.get("found", []), *_items(answer.get("found"), list)]}
            found = [w for w in words if w in got]
            return Marked({"found": found}, round(points * len(found) / len(words), 1))
        questions = content.puzzle.quiz if part == "quiz" else content.puzzle.spot_the_wrong_word
        picks: dict[str, Any] = {}
        for k, v in {**_items(answer.get("picks"), dict), **before.get("picks", {})}.items():
            if str(k) not in map(str, range(len(questions))) or not isinstance(v, int | str) or len(str(v)) > 60:
                raise AnswerError("unknown question or answer")
            picks[str(k)] = v
        right = {k: _right(questions[int(k)], v) for k, v in picks.items()}
        return Marked({"picks": picks, "right": right}, round(points * sum(right.values()) / len(questions), 1))

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return " ".join(c.word.lower() for c in content.words), None

    def review_view(self, content: Content) -> str:
        """The page only: the raw sentences are not shown to readers."""
        words = [{"word": c.word, "clue": c.clue, "meaning": c.meaning} for c in content.words]
        page = content.puzzle.model_dump(mode="json", include={"quiz", "spot_the_wrong_word"})
        return json.dumps({"word_search": words, **page}, ensure_ascii=False)

    def help_prompt(self, content: Content) -> str:
        rows = "\n".join(f"- {c.word}: {c.meaning}" for c in content.words)
        return ("words = for each word, in this order, the word in English and its meaning (at most 8 words):\n" + rows)

    def check_help(self, content: Content, help: Help) -> None:
        same_words(help.words, [c.word for c in content.words])

    def spoil(self, content: Content) -> Content:
        d = content.model_dump()
        for q in d["puzzle"]["quiz"]:  # mark a wrong option as the answer
            if q["type"] == "mcq":
                q["answer"] = (q["answer"] + 1) % len(q["options"])
        return Content.model_validate(d)


def _items(v: Any, kind: type) -> Any:
    if v is not None and (not isinstance(v, kind) or len(v) > 20):
        raise AnswerError("invalid answer")
    return v or kind()


def _right(q: Any, v: int | str) -> bool:
    if hasattr(q, "wrong"):  # spot the wrong word
        return str(v).strip().lower() == q.wrong.lower()
    if q.type == "blank":
        return str(v).strip().lower() in [a.lower() for a in (q.answer, *q.accept)]
    return type(v) is int and v == q.answer


CATEGORY = Puzzles()
