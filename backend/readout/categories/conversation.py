"""Everyday conversation: a short, natural dialogue for one situation, its useful phrases, and "what would you say?"."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import Field

from ..schema import MCQ, Strict
from ..speech import spoken
from .base import Category, Ctx, Marked, MarkOpts, WordHelp, same_words
from .marking import Question, mark_picks, shuffled, wrong_answers

SITUATIONS = (
    "ordering coffee when they don't have what you want", "asking a stranger for directions to the station",
    "calling a doctor's office to book an appointment", "returning shoes that are too small",
    "small talk with a new colleague on Monday morning", "asking your boss for a day off", "checking in at a hotel when the "
    "booking is missing", "telling a neighbour politely that the music is too loud", "inviting a friend to dinner",
    "saying no to an invitation without being rude", "buying a train ticket at the last minute", "saying sorry for being late",
    "asking a waiter for the bill and splitting it", "describing a headache at the pharmacy", "asking someone to repeat what they said",
    "joining a video call when your sound does not work", "asking for help in a clothes shop", "bargaining at a street market",
    "congratulating a friend on a new job", "comforting a friend who had a bad day", "taking a taxi and asking to stop early",
    "reporting a lost bag at the airport", "asking a teacher about homework", "borrowing something from a neighbour",
    "making plans for the weekend", "changing the time of a meeting", "introducing two friends to each other",
    "talking about the weather at a bus stop", "asking about the price of a flat to rent", "getting a haircut and saying what you want",
    "ordering food by phone", "complaining about cold food in a restaurant", "asking to try a dish without nuts",
    "giving a compliment and answering one", "ending a phone call politely", "asking a colleague for help with a computer",
    "telling the bank you lost your card", "saying goodbye to a colleague who is leaving", "asking to share a table in a full cafe",
    "talking about a film you both saw", "explaining why you did not answer a message", "picking up a parcel at the post office",
    "asking for a better seat on a plane", "offering your seat on a bus", "asking about opening hours by phone",
    "disagreeing politely in a meeting", "meeting a friend's parents for the first time", "asking for feedback on your work",
    "telling a friend they owe you money", "asking a gym about membership", "helping a tourist who is lost",
    "asking a flatmate to clean the kitchen", "talking to a plumber about a leaking tap", "catching up with an old friend",
)


class Line(Strict):
    who: Literal["a", "b"]
    text: str = Field(max_length=160)


class Phrase(Strict):
    phrase: str = Field(max_length=60, description="copied exactly from the dialogue")
    meaning: str = Field(max_length=140)


class Draft(Strict):
    title: str = Field(max_length=60)
    a: str = Field(max_length=24, description="who speaker a is, e.g. Customer")
    b: str = Field(max_length=24, description="who speaker b is, e.g. Barista")
    lines: list[Line] = Field(min_length=6, max_length=8)
    phrases: list[Phrase] = Field(min_length=3, max_length=3)
    questions: list[Question] = Field(min_length=2, max_length=2)


class Content(Strict):
    situation: str
    title: str
    a: str
    b: str
    lines: list[Line]
    phrases: list[Phrase]
    quiz: list[MCQ]


class Help(Strict):
    gist: str = Field(max_length=300)
    phrases: list[WordHelp]


def _plain(s: str) -> str:
    return " ".join("".join(c if c.isalnum() or c == "'" else " " for c in s.replace("’", "'").lower()).split())


class Conversation(Category[Content]):
    key, name, scored = "conversation", "Everyday conversation", True
    draft, content, help = Draft, Content, Help
    parts = {"quiz": 10}
    judge = (
        "A short everyday dialogue for adults who are learning English. accuracy: it is what polite people really say today, "
        "every reply answers the line before it, each phrase is explained correctly, and each question has exactly one "
        "natural, polite answer. level: short spoken sentences an intermediate learner can use the same day. fun: two real "
        "people with a small problem or a friendly joke, not a textbook."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=SITUATIONS[n]) for i, n in enumerate((0, 2, 7, 9, 13)))

    def subjects(self) -> tuple[str, ...]:
        return SITUATIONS

    def prompt(self, ctx: Ctx) -> str:
        return (
            f"Write a short everyday conversation. Situation: {ctx.subject}.\n"
            "a and b = who the two speakers are (a role or a first name). lines = 6-8 turns, starting with a, the speakers taking "
            "turns; each line is 1-2 short spoken sentences, at most 18 words, with contractions. Something small happens: a "
            "problem, a surprise or a friendly joke, and it is solved by the end. No digits; write numbers as words.\n"
            "phrases = the 3 most useful phrases to reuse in other situations, copied exactly from the lines (2-7 words), each "
            "with a simple meaning of at most 15 words.\n"
            "questions = two small new situations like this one, each asking what you would say. Exactly one option is natural and "
            "polite; the wrong ones are clearly too rude, off topic or not what people say, and not just less formal. "
            "why = what makes the right one work.\ntitle = short and friendly."
        )

    def prepare(self, data: dict[str, Any]) -> dict[str, Any]:
        if isinstance(data.get("phrases"), list):
            data["phrases"] = data["phrases"][:3]
        return data

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        if any(x.who != "ab"[i % 2] for i, x in enumerate(draft.lines)):
            raise ValueError("the speakers must take turns: a, b, a, b, ...")
        if any(c.isdigit() for x in draft.lines for c in x.text):
            raise ValueError("write numbers as words, without digits")
        said = [f" {_plain(x.text)} " for x in draft.lines]
        for p in draft.phrases:
            if not any(f" {_plain(p.phrase)} " in s for s in said):
                raise ValueError(f"this phrase is not in the dialogue word for word: {p.phrase!r}")
        return Content(**draft.model_dump(exclude={"questions"}), situation=ctx.subject,
                       quiz=shuffled(draft.questions, f"{ctx.subject}{ctx.day}"))

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        return mark_picks(content.quiz, answer, old, self.parts[part])

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.situation, content.title

    def speech(self, content: Content):
        lines = [spoken(x.text) for x in content.lines]
        return None, {"talk": (" ".join(lines), None), **{f"talk{i}": (t, None) for i, t in enumerate(lines)}}

    def help_prompt(self, content: Content) -> str:
        talk = "\n".join(f"{content.a if x.who == 'a' else content.b}: {x.text}" for x in content.lines)
        return (f"Conversation: {content.title}\n{talk}\n\ngist = what happens, in one or two sentences.\n"
                "phrases = for each of these, in this order, the phrase in English as word, and as meaning what a person says in "
                f"your language in the same moment (at most 12 words): {'; '.join(p.phrase for p in content.phrases)}.")

    def check_help(self, content: Content, help: Help) -> None:
        same_words(help.phrases, [p.phrase for p in content.phrases])

    def spoil(self, content: Content) -> Content:
        d = content.model_dump()
        texts = [x["text"] for x in d["lines"]][::-1]  # the replies no longer answer anything
        d["lines"] = [{**x, "text": t} for x, t in zip(d["lines"], texts)]
        return Content.model_validate({**d, "quiz": wrong_answers(content.quiz)})


CATEGORY = Conversation()
