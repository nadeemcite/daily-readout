"""An AI reviewer that scores a piece of content 1-5 and lists its mistakes. Used twice, with different models:
the nightly editor (run.write: rejects a draft and says why) and the eval judge (evals.py: checks the final result)."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from .. import llm
from ..modelcall import Attempts, ask
from ..schema import Strict

MIN_ACCURACY, MIN_FUN = 4, 3
SYSTEM = (
    "You are a strict, experienced English teacher and editor who reviews material before learners see it. "
    "Look for mistakes first, then score. Be fair: do not invent problems. "
    "Reply with ONE JSON object that matches the given JSON schema exactly; no markdown, no extra keys."
)
SCALE = (
    "\n\nFirst list real problems. Then score each 1-5: 5 = publish as is, 4 = fine with a tiny blemish, 3 = needs an edit, "
    "2 = poor, 1 = wrong or unusable. A wrong fact, wrong meaning or wrong answer means accuracy 2 or lower."
)


class Verdict(Strict):
    problems: list[str] = Field(max_length=8, description="real mistakes, each quoting the exact text; empty if none")
    accuracy: int = Field(ge=1, le=5)
    level: int = Field(ge=1, le=5)
    fun: int = Field(ge=1, le=5)

    @property
    def good(self) -> bool:
        return self.accuracy >= MIN_ACCURACY and self.level >= MIN_ACCURACY and self.fun >= MIN_FUN


def _trim(d: dict[str, Any]) -> dict[str, Any]:
    if isinstance(d.get("problems"), list):
        d["problems"] = d["problems"][:8]
    return d


def verdict(user: str, cfg: dict[str, Any], *, purpose: str, day: date | None = None, store: Any = None,
            attempts: Attempts | None = None, transport: llm.Transport | None = None) -> Verdict:
    v, _ = ask(Verdict, user + SCALE, system=SYSTEM, purpose=purpose, temperature=0.0, max_tokens=int(cfg["max_tokens"]),
               day=day or date.today(), store=store, models=list(cfg["models"]), check=lambda _: None,
               attempts=attempts or Attempts(), transport=transport, prepare=_trim, tries=3)
    return v


def content_prompt(cat: Any, content: Any) -> str:
    return f"Review this section.\nWhat matters: {cat.judge}\n\n{cat.review_view(content)}"


def help_prompt(asked: str, language: str, text: str) -> str:
    return (
        f"Review help text written for an English learner in {language}.\n"
        "accuracy: it says what the English really means in this context, with correct grammar and spelling. "
        "level: easy, everyday words a non-expert uses. fun: sounds like a friendly native speaker, not a machine "
        f"translation.\n\nWhat was asked:\n{asked}\n\nHelp text:\n{text}")
