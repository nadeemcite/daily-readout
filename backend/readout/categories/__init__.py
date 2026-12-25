"""Categories: each one is generated, checked, evaluated and fails on its own (replan stage 2)."""

from . import comic, puzzles, story, vocabulary
from .base import LANGS, Category, Ctx

CATEGORIES: dict[str, Category] = {m.CATEGORY.key: m.CATEGORY for m in (vocabulary, story, puzzles, comic)}
DEFAULTS = ("vocabulary", "story", "puzzles", "comic")

__all__ = ["CATEGORIES", "DEFAULTS", "LANGS", "Category", "Ctx"]
