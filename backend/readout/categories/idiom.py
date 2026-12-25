"""Idiom: one everyday English expression, how people really use it, and two questions marked by code."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from ..schema import MCQ, Strict
from ..speech import spoken
from .base import Category, Ctx, Marked, MarkOpts
from .marking import Question, mark_picks, shuffled, wrong_answers

IDIOMS = (
    "break the ice", "a piece of cake", "under the weather", "hit the sack", "once in a blue moon", "cost an arm and a leg",
    "let the cat out of the bag", "in hot water", "call it a day", "get cold feet", "on the same page", "the last straw",
    "bite off more than you can chew", "a blessing in disguise", "cut corners", "spill the beans", "keep an eye on",
    "pull someone's leg", "miss the boat", "get out of hand", "sit on the fence", "up in the air", "ring a bell",
    "hang in there", "go the extra mile", "kill two birds with one stone", "play it by ear", "back to square one",
    "add fuel to the fire", "bend over backwards", "the ball is in your court", "beat around the bush", "better late than never",
    "burn the midnight oil", "by the skin of your teeth", "a drop in the ocean", "easier said than done", "face the music",
    "a fish out of water", "from scratch", "get something off your chest", "give someone the cold shoulder",
    "have a lot on your plate", "head over heels", "hit the nail on the head", "in the long run", "it takes two to tango",
    "jump to conclusions", "keep your chin up", "learn the ropes", "make ends meet", "no pain, no gain", "off the top of my head",
    "on cloud nine", "on thin ice", "out of the blue", "over the moon", "pull yourself together", "put all your eggs in one basket",
    "rain or shine", "read between the lines", "see eye to eye", "sleep on it", "speak of the devil", "steal the show",
    "take it with a pinch of salt", "the elephant in the room", "the tip of the iceberg", "through thick and thin",
    "throw in the towel", "time flies", "turn over a new leaf", "twist someone's arm", "wrap your head around something",
    "you can't judge a book by its cover", "cross that bridge when we come to it", "get the hang of something",
    "in the same boat", "lose your touch", "on the tip of my tongue", "so far, so good", "think outside the box",
    "to make a long story short", "wear your heart on your sleeve", "a taste of your own medicine", "bark up the wrong tree",
    "get your act together", "have second thoughts", "keep someone posted", "touch base",
)


class Draft(Strict):
    meaning: str = Field(max_length=160, description="what it really means, in plain words")
    sounds_like: str = Field(max_length=160, description="the funny picture its words make if you take them literally")
    when: str = Field(max_length=200, description="who says it and when; formal or relaxed")
    examples: list[str] = Field(min_length=2, max_length=2)
    questions: list[Question] = Field(min_length=2, max_length=2)


class Content(Strict):
    idiom: str
    meaning: str
    sounds_like: str
    when: str
    examples: list[str]
    quiz: list[MCQ]


class Help(Strict):
    meaning: str = Field(max_length=300)
    examples: list[str] = Field(min_length=2, max_length=2)


class Idiom(Category[Content]):
    key, name, scored = "idiom", "Idiom", True
    draft, content, help = Draft, Content, Help
    parts = {"quiz": 10}
    judge = (
        "One English idiom for adults who are learning English. accuracy: the meaning and the note on when to use it are right, "
        "both examples sound like real people today, and each question has exactly one right answer. level: explanations are "
        "simpler than the idiom itself. fun: the literal picture makes you smile and the examples come from real life."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=s) for i, s in enumerate((
        "break the ice", "under the weather", "the ball is in your court", "pull someone's leg", "play it by ear")))

    def subjects(self) -> tuple[str, ...]:
        return IDIOMS

    def prompt(self, ctx: Ctx) -> str:
        return (
            f'Teach the English idiom "{ctx.subject}".\n'
            "meaning = what people mean by it, at most 15 easy words, without using the idiom. sounds_like = one playful sentence "
            "on the funny picture the words make if you take them literally. when = one or two short sentences: in what "
            "situation people say it, and whether it is relaxed or also fine at work.\n"
            "examples = two sentences from everyday life that use the idiom naturally (change its form if grammar needs it) and "
            "make the meaning clear, at most 18 words each.\n"
            "questions = first: a new short situation, and which sentence with the idiom fits it or what the speaker means; "
            "second: which of these situations is a good moment to use the idiom. Exactly one option may be right; the wrong ones "
            "are believable, for example the literal meaning. Never say where the idiom comes from."
        )

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        return Content(**draft.model_dump(exclude={"questions"}), idiom=ctx.subject,
                       quiz=shuffled(draft.questions, f"{ctx.subject}{ctx.day}"))

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        return mark_picks(content.quiz, answer, old, self.parts[part])

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.idiom, None

    def speech(self, content: Content):
        return None, {"idiom": (f"{spoken(content.idiom).rstrip('.')}.", None),
                      **{f"idiomEx{i}": (spoken(e), None) for i, e in enumerate(content.examples)}}

    def help_prompt(self, content: Content) -> str:
        return (f'Idiom: "{content.idiom}"\nMeaning: {content.meaning}\nWhen: {content.when}\n'
                f"Example 1: {content.examples[0]}\nExample 2: {content.examples[1]}\n\n"
                "meaning = what it really means and when people say it, at most 25 words. If your language has a well-known saying "
                "with the same meaning, add it; if you are not sure, leave it out.\n"
                "examples = what each example sentence means, in the same order, as natural full sentences. Say the meaning of the "
                "idiom, not its literal words.")

    def spoil(self, content: Content) -> Content:
        return Content.model_validate({**content.model_dump(), "quiz": wrong_answers(content.quiz),
                                       "meaning": "To cook a big dinner for the whole family."})


CATEGORY = Idiom()
