"""Edition content schema. Models (P2) must emit JSON that validates against `Edition`."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .scenes import ANIMATIONS, COMIC_ACTIONS, COMIC_PROPS, COMIC_SCENES, MOTIFS, SCENES_3D
from .speech import check_spoken, sentences, spoken


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Score(Strict):
    score: float
    max: float


class Masthead(Strict):
    edition_no: int = Field(ge=1)
    streak: int = Field(ge=0)
    best_streak: int = Field(ge=0)
    yesterday: Score | None = None
    tagline: str
    forecast: str
    headline: str


class WordWall(Strict):
    word: str
    part_of_speech: str
    ipa: str
    say_it: str
    meaning: str
    hinglish_hint: str
    examples: list[str] = Field(min_length=2, max_length=2)
    synonyms: list[str] = []
    opposites: list[str] = []
    illustration: Literal[MOTIFS] = "magnifier"  # animated SVG motif (P4), see scenes.MOTIFS
    source: Literal["lafzi", "new"]
    overdue_days: int = 0
    sentence_prompt: str


class TechStep(Strict):
    label: str = Field(max_length=24)
    caption: str = Field(max_length=160)


class TechWord(Strict):
    term: str
    expansion: str
    one_liner: str
    analogy: str
    interview_line: str
    # kv_cache: DOM animation (uses `tokens`); steps: generic step-through (uses `steps`);
    # SCENES_3D: three.js scenes (P4) that use `tokens` as object labels and `steps` as the 15-30 s timeline.
    animation: Literal[ANIMATIONS]
    tokens: list[str] = Field(default=[], max_length=8)
    steps: list[TechStep] = Field(default=[], max_length=6)
    facts: list[str] = []

    @model_validator(mode="after")
    def _anim(self) -> "TechWord":
        if self.animation == "kv_cache" and len(self.tokens) < 3:
            raise ValueError("kv_cache animation needs 3-8 tokens")
        if self.animation in SCENES_3D:
            if len(self.tokens) < 3:
                raise ValueError(f"{self.animation} scene needs 3-8 labels in tokens")
            if any(not t.strip() or len(t) > 18 for t in self.tokens):
                raise ValueError("scene labels must be 1-18 characters")
        if self.animation != "kv_cache" and len(self.steps) < 3:
            raise ValueError(f"{self.animation} animation needs 3-6 steps")
        return self


class DemoGrade(Strict):
    score: int = Field(ge=1, le=5)
    missed: list[str]
    nice: str


class Interview(Strict):
    topic: str
    difficulty: Literal["easy", "medium", "hard"]
    question: str
    hint: str
    model_answer: list[str] = Field(min_length=2)
    demo_grade: DemoGrade | None = None  # P1 samples only: stand-in until the grading API (P3)


class GlossEntry(Strict):
    """What a story word means *as it is used in that story* (tap a word on the page to see it)."""
    pos: str = Field(min_length=1, max_length=20)
    meaning: str = Field(min_length=2, max_length=160)


class ReadAloud(Strict):
    title: str
    kind: Literal["story", "news"]
    text: str
    # What the voice (Phonon) reads: same sentences, but numbers/symbols/acronyms written
    # the way they are said ("23" -> "twenty three"). Derived from `text` when omitted.
    speak: str | None = None
    tricky_words: list[str] = []
    demo_stumbles: list[str] = []  # P1 only: stand-in until server STT (P3)
    # story word key (speech.bare) -> meaning in context. Filled by one model call at generation time
    # (`readout glossary` backfills older editions); a word without an entry still plays its audio.
    glossary: dict[str, GlossEntry] = {}

    @model_validator(mode="after")
    def _length(self) -> "ReadAloud":
        n = len(self.text.split())
        if not 150 <= n <= 200:
            raise ValueError(f"read-aloud text must be 150-200 words, got {n}")
        if self.speak is None:
            self.speak = spoken(self.text)
        check_spoken(self.speak)
        a, b = len(sentences(self.text)), len(sentences(self.speak))
        if a != b:
            raise ValueError(f"read-aloud speak must have the same sentences as text ({b} vs {a})")
        return self


class WordSearchWord(Strict):
    word: str
    clue: str


class MCQ(Strict):
    type: Literal["mcq"] = "mcq"
    q: str
    options: list[str] = Field(min_length=3, max_length=4)
    answer: int
    why: str


class FillBlank(Strict):
    type: Literal["blank"] = "blank"
    q: str  # contains "____"
    answer: str
    accept: list[str] = []
    why: str


class SpotWrong(Strict):
    sentence: str
    wrong: str
    fix: str
    why: str


class Puzzle(Strict):
    word_search: list[WordSearchWord] = Field(min_length=4, max_length=10)
    grid_size: int = Field(default=11, ge=8, le=14)
    quiz: list[MCQ | FillBlank] = Field(min_length=3, max_length=3)
    spot_the_wrong_word: list[SpotWrong] = Field(min_length=1, max_length=3)


class Line(Strict):
    who: Literal["pixel", "zara"]
    text: str


class Panel(Strict):
    scene: Literal[COMIC_SCENES]
    caption: str | None = None
    lines: list[Line] = Field(min_length=1, max_length=2)
    mood: dict[Literal["pixel", "zara"], Literal["happy", "proud", "worried", "shocked", "smug"]] = {}
    # P4 (optional, so older scripts still validate): an SVG prop, a sound effect and what the actor does.
    prop: Literal[COMIC_PROPS] | None = None
    sfx: str | None = Field(default=None, max_length=14)
    action: Literal[COMIC_ACTIONS] = "talk"
    actor: Literal["pixel", "zara"] | None = None  # who does the action (default: the first speaker)

    @model_validator(mode="after")
    def _actor(self) -> "Panel":
        if self.actor is None:
            self.actor = self.lines[0].who
        if self.sfx is not None:
            self.sfx = self.sfx.strip() or None
        return self


class Comic(Strict):
    title: str
    panels: list[Panel] = Field(min_length=3, max_length=3)


class Flashback(Strict):
    series_no: int
    paper: str
    authors: str
    year: int
    paragraph: str
    link: str
    fun_fact: str


class CuriosityInbox(Strict):
    """'Kuch naya jaanna hai?' box. Wishes are saved via POST /api/wish; the generator fills the count."""

    queued: int = Field(default=0, ge=0)


class Asked(Strict):
    """'Tumne poocha tha': a wish from the Curiosity Inbox answered in this edition.
    placement=feature -> its own card; tech_word / story -> it replaced that section's topic/theme."""

    wish: str
    placement: Literal["feature", "tech_word", "story"]
    title: str | None = None
    paragraphs: list[str] = Field(default=[], max_length=3)
    fun_fact: str | None = None

    @model_validator(mode="after")
    def _feature(self) -> "Asked":
        if self.placement == "feature" and (not self.title or len(self.paragraphs) < 2):
            raise ValueError("a feature wish needs a title and 2-3 paragraphs")
        return self


class WeekDay(Strict):
    day: str
    word: str
    score: float
    max: float
    done: bool


class Sunday(Strict):
    cover_title: str
    cover_blurb: str
    mega_quiz: list[MCQ] = Field(min_length=3)
    report: list[WeekDay] = Field(min_length=1, max_length=7)
    teacher_note: str
    cover_image: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9a-f]{12}\.(webp|png|jpeg)$")


class Edition(Strict):
    date: date
    kind: Literal["regular", "lite", "sunday"] = "regular"
    masthead: Masthead
    word_wall: WordWall
    # A "lite" edition (fallback when the model fails) may leave these out.
    tech_word: TechWord | None = None
    interview: Interview | None = None
    read_aloud: ReadAloud | None = None
    puzzle: Puzzle
    comic: Comic | None = None
    flashback: Flashback
    asked: Asked | None = None
    curiosity: CuriosityInbox = CuriosityInbox()
    sunday: Sunday | None = None

    @model_validator(mode="after")
    def _sunday(self) -> "Edition":
        if (self.kind == "sunday") != (self.sunday is not None):
            raise ValueError("sunday block required iff kind == 'sunday'")
        if self.kind != "lite":
            missing = [k for k in ("tech_word", "interview", "read_aloud", "comic") if getattr(self, k) is None]
            if missing:
                raise ValueError(f"{', '.join(missing)} required unless kind == 'lite'")
        return self
