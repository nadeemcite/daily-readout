"""Categories: each one is generated, checked, evaluated and fails on its own (replan stages 2-5)."""

from . import (
    comic, conversation, curious_fact, idiom, interview, mistake, puzzles, research_paper, story, tech_word, vocabulary, you_asked)
from .base import LANGS, Category, Ctx

CATEGORIES: dict[str, Category] = {m.CATEGORY.key: m.CATEGORY for m in (
    vocabulary, idiom, story, conversation, mistake, puzzles, tech_word, interview, research_paper, curious_fact, comic)}
WRITTEN: dict[str, Category] = {**CATEGORIES, you_asked.CATEGORY.key: you_asked.CATEGORY}  # everything with evals
DEFAULTS = ("vocabulary", "story", "puzzles", "comic")

__all__ = ["CATEGORIES", "DEFAULTS", "LANGS", "WRITTEN", "Category", "Ctx"]
