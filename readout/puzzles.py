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
