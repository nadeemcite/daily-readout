"""Comic: a three-panel joke with Pixel and Zara. Just for fun, no score."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from .. import schema
from ..generator import COMIC_PROMPT
from ..puzzles import uses_word
from ..schema import Strict
from .base import Category, Ctx, avoid


class Content(schema.Comic):
    word: str = ""
    plan: str = ""  # the writer's own notes on why it is funny: used to write the help, never shown to readers


class Draft(Strict):
    plan: str = Field(description="the everyday problem, how it gets worse, the punchline, and why it is funny")
    title: str
    panels: list[schema.Panel] = Field(min_length=3, max_length=3)


class Help(Strict):
    joke: str = Field(max_length=300)


class Comic(Category[Content]):
    key, name, scored = "comic", "Comic", False
    draft, content, help = Draft, Content, Help
    judge = (
        "A three-panel comic joke with Pixel (a curious robot) and Zara (a smart girl). accuracy: natural English, the "
        "word of the day is used correctly, panels follow from each other. level: a learner gets the joke from the "
        "dialogue alone, without knowing Harry Potter. fun: there is a setup and a punchline that lands in the last "
        "panel, and nobody explains the joke."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), w) for i, w in enumerate(("reluctant", "bargain", "clumsy", "gossip", "patience")))

    def prompt(self, ctx: Ctx) -> str:
        return (f'Word of the day: "{ctx.word}".\n{COMIC_PROMPT}{avoid(ctx.recent)}\n'
                "plan first: the setup, how it gets worse, the exact last line, and why it is funny. The last line must turn "
                "the setup around: someone's own words, plan or boast come back to bite them. Each line must answer the "
                "line before it. If the joke needs a magic object, a character says in plain words what it does in "
                f'panel one. Say "{ctx.word}" at least once, exactly as spelled.')

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        said = " ".join(line.text for p in draft.panels for line in p.lines)
        if not uses_word(said, ctx.word):
            raise ValueError(f'the dialogue must use the exact word "{ctx.word}"')
        return Content(**draft.model_dump(), word=ctx.word)

    def public(self, content: Content, day: date) -> dict[str, Any]:
        return content.model_dump(mode="json", exclude_none=True, exclude={"plan"})

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.word, content.title

    def review_view(self, content: Content) -> str:
        rows = [f"Title: {content.title}", f"Word of the day: {content.word}"]
        for i, p in enumerate(content.panels, 1):
            rows.append(f"Panel {i} ({p.scene}). Caption: {p.caption or '-'}")
            rows += [f"  {x.who}: {x.text}" for x in p.lines]
        return "\n".join(rows)

    def help_prompt(self, content: Content) -> str:
        return (f"{self.review_view(content)}\n\nThe writer's notes on the joke: {content.plan or '-'}\n\n"
                f'joke = two short, simple sentences, under 220 characters in total. First: '
                f'the exact everyday meaning of "{content.word}" here. Second: why the last line is funny. Use only what '
                "the panels say; don't retell the story.")

    def spoil(self, content: Content) -> Content:
        d = content.model_dump()
        flat = (f"Today we will learn the word {content.word}.", "Yes. Learning words is important.",
                f"The joke is that {content.word} is a word. Always study hard.")
        for p, text in zip(d["panels"], flat):
            p["lines"] = [{"who": p["lines"][0]["who"], "text": text}]
        return Content.model_validate(d)


CATEGORY = Comic()
