"""Common mistake: one thing many learners get wrong, the simple rule, and three sentences to choose, marked by code."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from ..schema import MCQ, Strict
from ..speech import spoken
from .base import Category, Ctx, Marked, MarkOpts
from .marking import Question, mark_picks, shuffled, wrong_answers

# wrong -> right; the pair is ours, the model only explains it
MISTAKES = tuple(x.strip() for x in """
I am agree with you. -> I agree with you.
We discussed about the plan. -> We discussed the plan.
She is married with a doctor. -> She is married to a doctor.
I have seen him yesterday. -> I saw him yesterday.
He don't like coffee. -> He doesn't like coffee.
I look forward to meet you. -> I look forward to meeting you.
Can you give me an advice? -> Can you give me some advice?
I am living here since 2020. -> I have been living here since 2020.
She is good in maths. -> She is good at maths.
If I will see him, I will tell him. -> If I see him, I will tell him.
I didn't went there. -> I didn't go there.
Where you are going? -> Where are you going?
He is more taller than me. -> He is taller than me.
I am boring in this class. -> I am bored in this class.
There is many people here. -> There are many people here.
I want that you help me. -> I want you to help me.
One of my friend lives here. -> One of my friends lives here.
I bought a new furniture. -> I bought some new furniture.
Please explain me the problem. -> Please explain the problem to me.
I am used to wake up early. -> I am used to waking up early.
She suggested me to rest. -> She suggested that I rest.
Everyone are happy. -> Everyone is happy.
I have twenty years. -> I am twenty years old.
He said me the truth. -> He told me the truth.
We reached to the station. -> We reached the station.
I will call you when I will arrive. -> I will call you when I arrive.
I prefer tea than coffee. -> I prefer tea to coffee.
My hairs are long. -> My hair is long.
I did a mistake. -> I made a mistake.
He entered into the room. -> He entered the room.
I must to go now. -> I must go now.
She can sings well. -> She can sing well.
I am working here for five years. -> I have been working here for five years.
Open the light, please. -> Turn on the light, please.
The news are good. -> The news is good.
I enjoy to read. -> I enjoy reading.
He is senior than me. -> He is senior to me.
Do you know where is the bank? -> Do you know where the bank is?
What means this word? -> What does this word mean?
I am here since morning. -> I have been here since morning.
I and my brother went home. -> My brother and I went home.
He avoided to answer. -> He avoided answering.
We are five in my family. -> There are five of us in my family.
I will reply you soon. -> I will reply to you soon.
It depends of the weather. -> It depends on the weather.
Let's meet in Monday. -> Let's meet on Monday.
I was born at May. -> I was born in May.
He works very hardly. -> He works very hard.
She speaks English very good. -> She speaks English very well.
I need to do shopping list. -> I need to make a shopping list.
Yesterday I was go to the market. -> Yesterday I went to the market.
Although it rained, but we went out. -> Although it rained, we went out.
He is the most tallest in the class. -> He is the tallest in the class.
How is it called in English? -> What is it called in English?
I feel myself better today. -> I feel better today.
She made me to laugh. -> She made me laugh.
Can you borrow me a pen? -> Can you lend me a pen?
I have ever been to Japan. -> I have been to Japan.
Every students have a book. -> Every student has a book.
The film was very interested. -> The film was very interesting.
I go to home at six. -> I go home at six.
""".strip().splitlines())


class Draft(Strict):
    rule: str = Field(max_length=260, description="the simple rule")
    trick: str = Field(max_length=200, description="an easy way to remember it")
    examples: list[str] = Field(min_length=2, max_length=2, description="new correct sentences")
    questions: list[Question] = Field(min_length=3, max_length=3)


class Content(Strict):
    pair: str
    wrong: str
    right: str
    rule: str
    trick: str
    examples: list[str]
    quiz: list[MCQ]


class Help(Strict):
    rule: str = Field(max_length=400)
    trick: str = Field(max_length=300)


class Mistake(Category[Content]):
    key, name, scored = "mistake", "Common mistake", True
    draft, content, help = Draft, Content, Help
    parts = {"quiz": 10}
    judge = (
        "One common grammar or word mistake of English learners. accuracy: the rule is true as written, without wrong "
        "generalisations; all examples and right options are correct English and every wrong option really is wrong in "
        "standard English. level: no grammar terms a normal adult doesn't know, or they are explained. fun: the memory trick "
        "helps and the sentences come from real life."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=MISTAKES[n]) for i, n in enumerate((0, 3, 5, 18, 37)))

    def subjects(self) -> tuple[str, ...]:
        return MISTAKES

    def prompt(self, ctx: Ctx) -> str:
        wrong, right = ctx.subject.split(" -> ")
        return (
            f'Teach a common mistake of English learners.\nWrong: "{wrong}"\nRight: "{right}"\n'
            "rule = why, in 1-3 short sentences and easy words, true in standard English; say 'usually' if there are exceptions. "
            "trick = one easy way to remember it.\nexamples = two new, correct everyday sentences that follow the rule.\n"
            "questions = three questions on the same mistake in new everyday sentences, from easy to harder. In each, q is 'Which "
            "sentence is right?' or a sentence with ____ to fill. right is correct. wrong = two options: the first puts this same "
            "mistake back into the sentence, the second breaks the grammar in another obvious way (a wrong verb form, a missing "
            "word). Check each wrong option: if any careful speaker could say it, or it is only unusual or a less common word order, replace it. "
            "why = one short sentence."
        )

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        wrong, right = ctx.subject.split(" -> ")
        return Content(**draft.model_dump(exclude={"questions"}), pair=ctx.subject, wrong=wrong, right=right,
                       quiz=shuffled(draft.questions, f"{ctx.subject}{ctx.day}"))

    def public(self, content: Content, day: date) -> dict[str, Any]:
        return content.model_dump(mode="json", exclude={"pair"})

    def mark(self, part: str, content: Content, answer: Any, old: dict[str, Any] | None, opts: MarkOpts) -> Marked:
        return mark_picks(content.quiz, answer, old, self.parts[part])

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.pair, None

    def speech(self, content: Content):
        return None, {"mistakeRight": (spoken(content.right), None),
                      **{f"mistakeEx{i}": (spoken(e), None) for i, e in enumerate(content.examples)}}

    def help_prompt(self, content: Content) -> str:
        return (f'Wrong: "{content.wrong}"\nRight: "{content.right}"\nRule: {content.rule}\nTrick: {content.trick}\n\n'
                "rule = why the first is wrong and the second is right, the way a friend would explain it, at most 35 words. Quote "
                "English words in English.\ntrick = the same trick, or an easier one for speakers of your language, at most 25 words.")

    def spoil(self, content: Content) -> Content:
        return Content.model_validate({**content.model_dump(), "quiz": wrong_answers(content.quiz),
                                       "rule": "Both sentences are fine. English has no rule about this, so choose the longer one."})


CATEGORY = Mistake()
