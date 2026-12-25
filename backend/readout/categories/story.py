"""Read-aloud story: 120-200 words, read by the reader and by Phonon. Tap a word for its meaning in the story."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from .. import glossary, grading
from ..modelcall import GenerationError
from ..schema import GlossEntry, Strict
from ..speech import bare, check_spoken, sentences, spoken, story_words
from .base import AnswerError, Category, Ctx, Marked, MarkOpts, WordHelp, avoid, same_words

LENGTH = (120, 200)
THEMES = (
    "a small kindness between strangers", "a market bargain that goes wrong", "a lost key", "a surprise visit",
    "a cooking disaster", "a train journey", "the first day at a new job", "an old photograph", "a rainy day",
    "a pet with a secret", "neighbours and a noisy night", "a birthday nobody remembered", "a phone left in a taxi",
    "learning to ride, swim or drive late in life", "a mountain walk", "a letter that arrives years late",
    "a team that always loses", "a power cut", "a clever child and a stubborn adult", "a wedding mix-up",
    "a night in a strange hotel", "a garden with one odd plant", "a small lie that grows", "a long queue",
    "a grandparent's trick", "a day by the sea", "a borrowed coat", "a shop that sells only one thing",
)


class Draft(Strict):
    plan: str = Field(description="who wants what, what goes wrong, how it gets worse, the ending, and why it all makes sense")
    title: str = Field(max_length=70)
    text: str = Field(description="about 165 words in 14-16 sentences")
    tricky_words: list[str] = Field(min_length=3, max_length=6)


class Content(Strict):
    title: str
    text: str
    speak: str
    tricky_words: list[str]
    glossary: dict[str, GlossEntry] = {}


class Help(Strict):
    gist: str = Field(max_length=300)
    tricky_words: list[WordHelp]


class Story(Category[Content]):
    key, name, scored = "story", "Read-aloud story", True
    parts = {"read": 10.0}
    draft, content, help = Draft, Content, Help
    judge = (
        "A short story read aloud by learners. accuracy: correct, natural English; the plot makes sense from start to "
        "end; each glossary meaning fits how the word is used in this story. level: short clear sentences an "
        "intermediate learner can say aloud, with only a few harder words. fun: a real little story with a problem and "
        "a satisfying or surprising ending, not a moral lesson or a list of events. Part-of-speech labels in the "
        "glossary are only a rough guide: ignore quibbles about them."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), w, theme=t) for i, (w, t) in enumerate((
        ("reluctant", "a borrowed coat"), ("bargain", "a power cut"), ("clumsy", "a wedding mix-up"),
        ("patience", "a long queue"), ("gossip", "neighbours and a noisy night"))))

    def prompt(self, ctx: Ctx) -> str:
        return (
            f"Write a short story for the reader to read aloud. Theme: {ctx.theme}.{avoid(ctx.recent)}\n"
            "plan first, in 3-4 short sentences: one clear character wants something, one thing gets in the way, it gets "
            "worse, and a surprise ends it. Every event must cause the next one, people must have a believable reason "
            "for what they do, and the surprise must explain something the reader already noticed. Keep it to one "
            "place, two characters and one important object. Then write exactly that story.\n"
            "Open with something already happening. No moral at the end.\n"
            "text = one paragraph, about 165 words: 14-16 sentences of 9-13 words. Fewer than 120 or more than 200 "
            "words is rejected. Easy to say aloud: short sentences, common words, a little dialogue. No digits, "
            "symbols or lists; write numbers as words.\n"
            f'If the word "{ctx.word}" fits the story naturally, use it once; if it does not, leave it out.\n'
            "tricky_words = the 3-6 hardest words in the text, exactly as they appear there, lowercase.\n"
            "title = short and curious, without giving away the ending."
        )

    def prepare(self, data: dict[str, Any]) -> dict[str, Any]:
        text = data.get("text")
        if isinstance(text, str):
            data["text"] = text = " ".join(text.split())
        if isinstance(data.get("tricky_words"), list) and isinstance(text, str):
            there = story_words(text)
            words = [bare(str(w)) for w in data["tricky_words"]]
            data["tricky_words"] = list(dict.fromkeys(w for w in words if w in there))[:6]
        return data

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        n, (lo, hi) = len(draft.text.split()), LENGTH
        if not lo <= n <= hi:
            raise ValueError(f"text must be {lo}-{hi} words, got {n}")
        if any(c.isdigit() for c in draft.text):
            raise ValueError("write numbers as words, without digits")
        speak = spoken(draft.text)
        check_spoken(speak)
        if len(sentences(speak)) != len(sentences(draft.text)):
            raise ValueError("avoid abbreviations: the spoken text must have the same sentences")
        return Content(**draft.model_dump(exclude={"plan"}), speak=speak)

    def finish(self, content: Content, ask_opts: dict[str, Any]) -> Content:
        try:
            return content.model_copy(update={"glossary": glossary.make_for_text(content.text, **ask_opts)})
        except GenerationError as e:  # the story still works; the page says the meaning isn't ready
            ask_opts["attempts"].log.append(f"glossary skipped: {e}")
            return content

    def public(self, content: Content, day: date) -> dict[str, Any]:
        return content.model_dump(mode="json", exclude={"speak"})

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        """answer = {"audio": bytes, "type": mime, "seconds": float}. The recording is never stored."""
        if not isinstance(answer, dict) or not isinstance(answer.get("audio"), bytes):
            raise AnswerError("send a recording")
        opts.charge()
        tr = grading.transcribe(answer["audio"], answer["type"], seconds=answer["seconds"] or 60, day=opts.day,
                                store=opts.store)
        # fillers (uh, um, hmm) count as fluency, not as reading mistakes
        said = [w for w in tr["words"] if not grading.is_filler(str(w.get("word", "")))]
        text = " ".join(str(w["word"]) for w in said) if tr["words"] else tr["text"]
        r = grading.find_stumbles(content.text, text, said)
        fb = {k: r[k] for k in ("stumbles", "stumble_idx", "coverage", "accuracy", "read_words")}
        if flu := grading.fluency(tr["words"], tr.get("events")):
            fb["fluency"] = flu
        return Marked({"transcript": tr["text"][:6000], "seconds": round(answer["seconds"], 1)},
                      grading.read_points(r["coverage"], r["accuracy"], self.parts[part]), None, fb, tr["model"])

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return ctx.theme, content.title

    def speech(self, content: Content):
        return content.speak, {f"w:{k}": (f"{spoken(shown)}.", None) for k, shown in story_words(content.text).items()}

    def review_view(self, content: Content) -> str:
        words = "\n".join(f"- {k}: {g.meaning}" for k, g in content.glossary.items())
        return f"Title: {content.title}\n{content.text}" + (f"\n\nGlossary (tap a word):\n{words}" if words else "")

    def help_prompt(self, content: Content) -> str:
        return (
            f"Story: {content.title}\n{content.text}\n\n"
            "gist = one or two sentences on the first half only: who it is about and what problem they have. Do not mention "
            "how it is solved or anything from the last five sentences.\n"
            "tricky_words = for each of these words, in this order, the word in English and its meaning in this story, "
            "exactly and only what it means there "
            f"(at most 8 words): {', '.join(content.tricky_words)}."
        )

    def check_help(self, content: Content, help: Help) -> None:
        same_words(help.tricky_words, content.tricky_words)

    def spoil(self, content: Content) -> Content:
        s = sentences(content.text)
        text = " ".join(s[::-1]).replace(" was ", " were ").replace(" the ", " a ")  # backwards, with broken grammar
        return content.model_copy(update={"text": text})


CATEGORY = Story()
