"""Research paper: one paper from the '100 Research Papers That Changed AI' list, told in simple English. Not scored."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from .. import papers
from ..schema import Strict
from ..speech import spoken
from .base import Category, Ctx


class Draft(Strict):
    problem: str = Field(max_length=420, description="what was hard before this paper")
    idea: str = Field(max_length=520, description="the key idea")
    impact: str = Field(max_length=420, description="why it mattered")
    fun_fact: str = Field(max_length=260)


class Content(Draft):
    no: int
    paper: str
    year: int
    link: str


class Help(Strict):
    gist: str = Field(max_length=500)


def _paper(title: str) -> papers.Paper:
    return next(p for p in papers.load() if p.title == title)


class ResearchPaper(Category[Content]):
    key, name, scored = "research_paper", "Research paper", False
    draft, content, help = Draft, Content, Help
    judge = (
        "One famous AI paper told in simple English. accuracy: the problem, idea and impact are those of this very paper, and "
        "nothing is invented or credited to the wrong work. level: a curious adult who is still learning English and does not "
        "know the field can follow it; technical words are explained. fun: it reads like a story, not an abstract."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=papers.load()[n - 1].title) for i, n in enumerate((1, 2, 31, 61, 97)))

    def subjects(self) -> tuple[str, ...]:
        return tuple(p.title for p in papers.load())

    def prompt(self, ctx: Ctx) -> str:
        p = _paper(ctx.subject)
        return (
            f'Tell the story of this AI research paper: "{p.title}" ({p.year}).\n'
            "problem = what people could not do well before it. idea = the key idea, with one everyday comparison. impact = "
            "what changed because of it. Each part is 25-45 words in short, simple sentences; explain every technical word.\n"
            "fun_fact = one true, surprising thing about the paper or its idea. Write only what you are sure of: no invented "
            "numbers, quotes, names or dates. If you are not sure of a detail, leave it out."
        )

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        for k in ("problem", "idea", "impact"):
            n = len(getattr(draft, k).split())
            if not 18 <= n <= 60:
                raise ValueError(f"{k} has {n} words; write 25-45")
        p = _paper(ctx.subject)
        return Content(**draft.model_dump(), no=p.no, paper=p.title, year=p.year, link=p.link)

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.paper, None

    def speech(self, content: Content):
        return None, {"paper": (spoken(f"{content.problem} {content.idea} {content.impact}"), None)}

    def review_view(self, content: Content) -> str:
        return (f"Paper: {content.paper} ({content.year})\nProblem: {content.problem}\nIdea: {content.idea}\n"
                f"Impact: {content.impact}\nFun fact: {content.fun_fact}")

    def help_prompt(self, content: Content) -> str:
        return (f"{self.review_view(content)}\n\n"
                "gist = the problem, the idea and why it mattered, in 2-3 short sentences, the way you would tell a friend. "
                "Keep technical words people say in English in English.")

    def spoil(self, content: Content) -> Content:
        return content.model_copy(update={
            "idea": "The authors invented the first web browser. It let people open pages with a mouse, a bit like turning "
                    "the pages of a book, and it had nothing to do with learning from data."})


CATEGORY = ResearchPaper()
