"""Deterministic puzzle generators (seeded by edition date)."""

from __future__ import annotations

import random
import string
from dataclasses import dataclass

DIRS = [(0, 1), (1, 0), (1, 1), (-1, 1), (0, -1), (-1, 0), (-1, -1), (1, -1)]


@dataclass
class Placement:
    word: str
    row: int
    col: int
    dr: int
    dc: int

    def cells(self) -> list[tuple[int, int]]:
        return [(self.row + i * self.dr, self.col + i * self.dc) for i in range(len(self.word))]


def word_search(words: list[str], size: int, seed: str, *, allow_backwards: bool = True) -> tuple[list[list[str]], list[Placement]]:
    rng = random.Random(seed)
    dirs = DIRS if allow_backwards else DIRS[:4]
    clean = [w.upper().replace(" ", "") for w in words]
    if any(len(w) > size for w in clean):
        raise ValueError("word longer than grid")
    for _attempt in range(200):
        grid: list[list[str]] = [[""] * size for _ in range(size)]
        placed: list[Placement] = []
        ok = True
        for w in sorted(clean, key=len, reverse=True):
            options = []
            for dr, dc in dirs:
                for r in range(size):
                    for c in range(size):
                        p = Placement(w, r, c, dr, dc)
                        cells = p.cells()
                        if all(0 <= rr < size and 0 <= cc < size for rr, cc in cells) and all(
                            grid[rr][cc] in ("", ch) for (rr, cc), ch in zip(cells, w)
                        ):
                            overlap = sum(grid[rr][cc] == ch for (rr, cc), ch in zip(cells, w))
                            options.append((overlap, rng.random(), p))
            if not options:
                ok = False
                break
            # prefer a little overlap, but keep variety
            options.sort(key=lambda o: (-o[0], o[1]))
            pick = options[0][2] if options[0][0] and rng.random() < 0.4 else rng.choice(options)[2]
            for (rr, cc), ch in zip(pick.cells(), w):
                grid[rr][cc] = ch
            placed.append(pick)
        if ok:
            for r in range(size):
                for c in range(size):
                    if not grid[r][c]:
                        grid[r][c] = rng.choice(string.ascii_uppercase)
            order = {w: i for i, w in enumerate(clean)}
            placed.sort(key=lambda p: order[p.word])
            return grid, placed
    raise RuntimeError("could not place all words")


# ---------------------------------------------------------------- quiz + spot-the-wrong-word
# Built in code from (word, clue, meaning, two sentences). The model (or the word bank, in a lite
# edition) only supplies those clues/sentences; which word goes where, the options, their order
# and the answers are all decided here, seeded by the edition date.

@dataclass
class PuzzleWord:
    word: str
    clue: str
    meaning: str
    sentence_a: str  # uses the word exactly once (fill-in-the-blank)
    sentence_b: str  # uses the word exactly once (spot the wrong word)


def _find(sentence: str, word: str) -> tuple[int, int] | None:
    import re

    m = re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", sentence, re.I)
    return (m.start(), m.end()) if m else None


def uses_word(sentence: str, word: str) -> bool:
    return _find(sentence, word) is not None


def _blank(sentence: str, word: str) -> str:
    a, b = _find(sentence, word)  # type: ignore[misc]
    return sentence[:a] + "____" + sentence[b:]


def _swap(sentence: str, word: str, other: str) -> str:
    """Put `other` where `word` was, keeping only a trailing . or , on that token
    (the page matches tokens with those two stripped)."""
    tokens = sentence.split(" ")
    for i, t in enumerate(tokens):
        if _find(t, word):
            tail = t.rstrip()[-1] if t.rstrip()[-1:] in ".," else ""
            tokens[i] = (other[:1].upper() + other[1:] if i == 0 else other) + tail
            return " ".join(tokens)
    raise ValueError(f"{word!r} not in sentence")


def grid_size_for(words: list[str]) -> int:
    return min(14, max(11, max(len(w) for w in words) + 1))


def build_puzzle(main: PuzzleWord, others: list[PuzzleWord], seed: str) -> dict:
    """Puzzle-schema dict: word search (all words), 3 quiz questions, 2 spot-the-wrong-word."""
    if len(others) < 3:
        raise ValueError("need the main word + at least 3 other words")
    rng = random.Random(f"quiz:{seed}")
    allw = [main, *others]
    for p in allw:
        for s in (p.sentence_a, p.sentence_b):
            if not uses_word(s, p.word):
                raise ValueError(f"sentence for {p.word!r} does not use it: {s!r}")

    def options(answer: PuzzleWord, pool: list[PuzzleWord]) -> tuple[list[str], int]:
        opts = [answer.word] + [p.word for p in rng.sample([p for p in pool if p is not answer], 3)]
        rng.shuffle(opts)
        return opts, opts.index(answer.word)

    o1, a1 = options(main, allw)
    o3, a3 = options(others[1], allw)
    quiz = [
        {"type": "mcq", "q": f"Which word means: “{main.meaning}”?", "options": o1, "answer": a1,
         "why": f"“{main.word}” means {main.meaning[:1].lower() + main.meaning[1:]}"},
        {"type": "blank", "q": _blank(others[0].sentence_a, others[0].word), "answer": others[0].word,
         "accept": [others[0].word.lower()], "why": f"“{others[0].word}”: {others[0].meaning}"},
        {"type": "mcq", "q": f"Pick the word that fits: {_blank(others[1].sentence_a, others[1].word)}",
         "options": o3, "answer": a3, "why": f"“{others[1].word}”: {others[1].meaning}"},
    ]
    spots = []
    for p in (main, others[2]):
        decoy = rng.choice([q.word for q in allw if q is not p])
        spots.append({"sentence": _swap(p.sentence_b, p.word, decoy), "wrong": decoy.lower(), "fix": p.word,
                      "why": f"It should be “{p.word}”: {p.meaning[:1].lower() + p.meaning[1:]}"})
    words = [p.word for p in allw]
    return {
        "word_search": [{"word": p.word, "clue": p.clue} for p in allw],
        "grid_size": grid_size_for(words),
        "quiz": quiz,
        "spot_the_wrong_word": spots,
    }
