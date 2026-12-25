"""Evals: does a model, with the current prompt, write good enough content for one category (or one help language)?

For each fixed case: generate with the production code (rule checks and the editor included), then an AI judge, a
different model from the editor, scores accuracy, level and fun from 1 to 5. The judge is itself tested in every run: it must reject a spoiled copy.
A pass is written to approved.json together with a fingerprint of the prompt, schema and settings. The nightly job only
uses pairs listed there, so changing a prompt or model has no effect until its evals pass again.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from statistics import mean
from typing import Any

from .. import llm
from ..modelcall import Attempts, GenerationError, inline_schema
from . import Category, review, run
from .base import HELP_SYSTEM, LANGS, SYSTEM
from .review import Verdict

APPROVED = Path(__file__).with_name("approved.json")
PASS = {"accuracy": 4.0, "level": 4.0, "fun": 3.5}   # averages over the cases
# and no single case below review.MIN_ACCURACY

@dataclass
class Case:
    label: str
    verdict: Verdict | None = None
    error: str = ""
    retries: int = 0
    judge_caught_bad: bool | None = None
    content: Any = None


@dataclass
class Report:
    name: str
    model: str
    cases: list[Case] = field(default_factory=list)

    def score(self, k: str) -> float:
        got = [getattr(c.verdict, k) for c in self.cases if c.verdict]
        return round(mean(got), 2) if got else 0.0

    @property
    def passed(self) -> bool:
        return (all(c.verdict and c.verdict.accuracy >= review.MIN_ACCURACY for c in self.cases)
                and all(self.score(k) >= v for k, v in PASS.items())
                and all(c.judge_caught_bad is not False for c in self.cases)
                and any(c.judge_caught_bad for c in self.cases))


def name_of(cat: Category, lang: str | None = None) -> str:
    return f"{cat.key}/{lang}" if lang else cat.key


def fingerprint(cat: Category, lang: str | None = None) -> str:
    """Changes whenever the prompt, schema or settings of this category (or help language) change.
    The help editor (run.HELP_WANT, HELP_ROUNDS) is left out: it only filters what an approved writer makes."""
    if lang:
        cfg = {k: v for k, v in run.settings("help").items() if k != "models"}
        parts: list[Any] = [HELP_SYSTEM, LANGS[lang], inspect.getsource(type(cat).help_prompt), inspect.getsource(run.help_prompt), cat.help.model_json_schema(), cfg]
    else:
        cfg = {k: v for k, v in run.settings(cat.key).items() if k != "models"}
        parts = [SYSTEM, cat.prompt(cat.cases[0]), inline_schema(cat.draft.model_json_schema()), cfg,
                 cat.judge, review.SYSTEM, review.SCALE, run.settings("editor")]
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _read() -> dict[str, Any]:
    return json.loads(APPROVED.read_text(encoding="utf-8")) if APPROVED.exists() else {}


def approved(cat: Category, models: list[str], lang: str | None = None) -> list[str]:
    """The configured models, in order, that passed the evals for the current prompt."""
    ok, fp = _read().get(name_of(cat, lang), {}), fingerprint(cat, lang)
    return [m for m in models if ok.get(m, {}).get("fingerprint") == fp]


def approve(cat: Category, rep: Report, lang: str | None = None) -> None:
    data = _read()
    data.setdefault(name_of(cat, lang), {})[rep.model] = {
        "fingerprint": fingerprint(cat, lang), "on": date.today().isoformat(),
        **{k: rep.score(k) for k in PASS}, "cases": len(rep.cases)}
    APPROVED.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- judging
def judge_content(cat: Category, content: Any, transport: llm.Transport | None = None) -> Verdict:
    return review.verdict(review.content_prompt(cat, content), run.settings("judge"), purpose="judge", transport=transport)


def judge_help(cat: Category, content: Any, help: Any, lang: str, transport: llm.Transport | None = None) -> Verdict:
    return review.verdict(review.help_prompt(cat.help_prompt(content), LANGS[lang], run.dumps(help)),
                          run.settings("judge"), purpose="judge", transport=transport)


# ---------------------------------------------------------------- running
def run_content(cat: Category, model: str, *, transport: llm.Transport | None = None) -> Report:
    def one(i: int) -> Case:
        ctx, a = cat.cases[i], Attempts()
        c = Case(ctx.subject or ctx.word)
        try:
            c.content, _ = run.write(cat, ctx, [model], attempts=a, transport=transport)
            c.verdict = judge_content(cat, c.content, transport)
            if i == 0:
                c.judge_caught_bad = not judge_content(cat, cat.spoil(c.content), transport).good
        except GenerationError as e:
            c.error = str(e)
        c.retries = len(a.log)
        return c

    with ThreadPoolExecutor(3) as ex:
        return Report(name_of(cat), model, list(ex.map(one, range(len(cat.cases)))))


def run_help(cat: Category, contents: list[Any], lang: str, model: str, *,
             transport: llm.Transport | None = None) -> Report:
    """`contents`: English content to explain. The spoiled copy is the help for a different item."""
    def one(content: Any) -> Case:
        a, c = Attempts(), Case(cat.topic(content, cat.cases[0])[0])
        try:
            c.content, _ = run.write_help(cat, content, lang, [model], day=date.today(), attempts=a, transport=transport)
            c.verdict = judge_help(cat, content, c.content, lang, transport)
        except GenerationError as e:
            c.error = str(e)
        c.retries = len(a.log)
        return c

    with ThreadPoolExecutor(3) as ex:
        cases = list(ex.map(one, contents))
    if len(cases) > 1 and cases[1].content:
        try:
            cases[0].judge_caught_bad = not judge_help(cat, contents[0], cases[1].content, lang, transport).good
        except GenerationError as e:
            cases[0].error = str(e)
    return Report(name_of(cat, lang), model, cases)
