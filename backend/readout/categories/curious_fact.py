"""Curious fact: one surprising, true thing and why it is so. Not scored. The fact is ours; the model only explains it."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from ..schema import Strict
from ..speech import spoken
from .base import Category, Ctx

# fact | what is behind it: ours too, so the model retells it instead of remembering it
NOTES = dict(tuple(p.strip() for p in x.split(" | ")) for x in """
honey can stay good for thousands of years | it has almost no water and is acidic (a little sour, like lemon), so germs cannot grow; very old honey was found in Egyptian tombs; it spoils if water gets in
octopuses have three hearts and blue blood | two hearts push blood through the gills, one through the body; the blood carries oxygen with copper, not iron, and copper makes it blue
bananas are berries, but strawberries are not | for a botanist a berry grows from one flower with one ovary and has its seeds inside; a strawberry grows from a flower with many ovaries
wombats make cube-shaped poo | parts of the gut wall are stiffer than others and press the very dry poo into cubes; wombats leave it on rocks as a sign to others
hot water can sometimes freeze faster than cold water | called the Mpemba effect after a Tanzanian student who noticed it while making ice cream; it does not happen every time; hot water loses some water as steam, but scientists still disagree about the cause
sharks are older than trees | sharks appeared around 450 million years ago, the first real trees around 380 million years ago
your stomach grows a new lining every few days | its acid is strong enough to hurt it, so the cells on the inside are replaced all the time, and slime protects them
the Eiffel Tower is taller in summer | it is made of iron, and metal gets a little bigger when it is warm; the difference can be up to about 15 centimetres
a group of flamingos is called a flamboyance | flamboyant means bright and showy, and the birds are pink from the small shrimps and algae they eat
sea otters sometimes hold hands while they sleep | they sleep floating on their backs and must not drift apart; more often they wrap themselves in seaweed for the same reason
stars are missing in most photos taken on the Moon | the ground and the white suits were very bright in the sunlight, so the camera was set for bright light and the weak stars did not show
lightning is hotter than the surface of the Sun | the air in a flash reaches about 30,000 degrees Celsius, about five times the surface of the Sun, but only for a moment; the hot air bursts outwards, and that is thunder
there are more possible chess games than atoms in the part of the universe we can see | after only a few moves there are already millions of positions, and every move multiplies the choices
cats cannot taste sweetness | one of the genes for the sweet taste is broken in cats; they eat meat, so they never needed it
sound travels more than four times faster in water than in air | the tiny parts of water are packed close together and pass the push on quickly; whales can hear each other from far away
the shortest war in history lasted less than an hour | in 1896 a new sultan of Zanzibar took power without Britain's agreement and refused to leave; British ships fired at the palace, and it was over after about 40 minutes
some turtles can take in oxygen through their bottom | in winter they stay under the ice for months; their body is cold and needs little oxygen, and the skin there takes it from the water
a fluffy white cloud can weigh as much as a hundred elephants | it holds hundreds of tonnes of tiny water drops, spread over a huge space and so small that rising air holds them up
bees tell each other where flowers are by dancing | the direction of the dance shows the way compared with the Sun, and a longer dance means a longer way
Oxford University is older than the Aztec Empire | teaching in Oxford began around 1096, the Aztecs founded their capital city in 1325
astronauts grow a little taller in space | without weight pressing on it the spine stretches, by up to about three percent; back on Earth they shrink again
hippos cannot really swim | their bodies are heavy and dense, so they walk or jump along the bottom of the river; they can hold their breath for about five minutes
the smell of rain has its own name, petrichor | plants leave oils on dry ground and tiny living things in the soil make a smelly substance; raindrops throw both into the air
sloths can hold their breath longer than dolphins | they can slow their heart a lot and may stay under water for up to 40 minutes; most dolphins come up after about ten
carrots were not always orange | the first farmed carrots were mostly purple and yellow; orange ones became common in the Netherlands around the 1600s
Antarctica is the largest desert in the world | a desert is a place with very little rain or snow, not a hot place; the middle of Antarctica gets only a few centimetres a year
crows can remember human faces | in a study people with a certain mask caught crows; years later the birds still shouted at that mask, also birds that had not been caught
the dot over the letter i has a name, tittle | it comes from a Latin word for a small mark; writers added it hundreds of years ago so that i was easier to see next to other letters
one metal can melt in your hand | it is called gallium and melts at about 30 degrees Celsius, less than body heat; it is used in electronics
the heart of a blue whale weighs as much as a small motorbike | about 180 kilos; when the whale dives, it beats only a few times a minute
trees can warn each other through the air | when insects eat the leaves, some trees give off a smell; trees nearby notice it and make their leaves taste bad
Scotland's national animal is the unicorn | it has been a sign of Scottish kings for hundreds of years, because it stood for power and freedom
goosebumps are left over from when our ancestors had more hair | a tiny muscle pulls each hair up; with thick hair this kept them warm and made them look bigger when they were afraid
some penguins give their partner pebbles | they build nests of small stones to keep the eggs away from cold water, so a good stone is a useful present; some even steal them
Saturn would float in water if there were a big enough bath | it is made mostly of light gases, so on average it is less dense than water
the Moon is slowly moving away from Earth | about 4 centimetres a year, as fast as fingernails grow; the tides in our seas push it outwards; we know this from mirrors left on the Moon
a pineapple takes about two years to grow | each plant makes one fruit at a time, from many small flowers that join together
the designer of the Pringles can is partly buried in one | he was so proud of it that he asked his children, and after he died in 2008 they put some of his ashes in a can
butterflies taste with their feet | sensors there tell a female whether a leaf is good food for her caterpillars before she lays eggs on it
we are a little taller in the morning than in the evening | soft discs between the bones of the back are pressed flat during the day and fill up again while we lie down; the difference is about one centimetre
water can boil and freeze at the same time | at a very low pressure and just above zero degrees, water, ice and steam exist together; it is called the triple point
it is very hard to fold a sheet of paper in half more than seven times | each fold doubles the layers, so after seven there are already 128; with a huge, thin roll a student managed twelve
an ostrich's eye is bigger than its brain | the eye is about 5 centimetres wide; it helps the bird see hunting animals from far away on open land, and then it runs
yawning is contagious | seeing, hearing or even reading about it can start it; it happens more with people we are close to; scientists still study why
Mount Everest grows a little every year | two huge pieces of the Earth's surface push against each other and lift it by a few millimetres a year, while wind and ice wear it down
elephants can hear with their feet | their deep calls also travel through the ground, and sensitive feet pick up the shaking; it reaches the ear through the bones
the Great Wall of China cannot be seen from the Moon | it is long but only a few metres wide and has the colour of the ground; from that far away it is like seeing a hair from kilometres away
people once used bread to rub out pencil marks | soft bread without the crust picks up the grey powder; rubber took over around 1770
spicy food tricks your mouth into feeling heat | capsaicin in chillies switches on the same nerves that warn you about real heat, though nothing is hot; milk helps better than water
""".strip().splitlines())
FACTS = tuple(NOTES)


class Draft(Strict):
    title: str = Field(max_length=70)
    text: str = Field(max_length=700, description="two or three easy sentences on the fact, then why it is so")
    try_this: str = Field(max_length=220, description="a question to think about, or something small to look for today")


class Content(Draft):
    fact: str


class Help(Strict):
    gist: str = Field(max_length=400)


class CuriousFact(Category[Content]):
    key, name, scored = "curious_fact", "Curious fact", False
    draft, content, help = Draft, Content, Help
    judge = (
        "One surprising fact explained for adults who are learning English. accuracy: everything is true and the reason given is "
        "the real one; doubts among scientists are said openly. level: short, easy sentences; hard words are explained. fun: it "
        "makes you want to tell a friend."
    )
    cases = tuple(Ctx(date(2026, 1, 5 + i), "", subject=s) for i, s in enumerate((
        "honey can stay good for thousands of years", "the Eiffel Tower is taller in summer",
        "hot water can sometimes freeze faster than cold water", "the shortest war in history lasted less than an hour",
        "an ostrich's eye is bigger than its brain")))

    def subjects(self) -> tuple[str, ...]:
        return FACTS

    def prompt(self, ctx: Ctx) -> str:
        return (
            f"Explain this curious fact: {ctx.subject}.\nWhat is behind it: {NOTES[ctx.subject]}.\n"
            "text = one paragraph of 60-90 words: the fact itself first, then what is behind it, with one comparison from everyday "
            "life that really fits. One idea per sentence, at most 12 words in a sentence, everyday words; explain a hard word "
            "right away. Use only what stands here: retell it in your own easy words, keep what is most surprising, and add no "
            "other facts, names or numbers. If scientists are not sure, say so next to the idea it is about.\n"
            "try_this = one short, friendly question about this fact that the reader can answer or ask a friend, not a repeat of the text.\n"
            "title = short and curious."
        )

    def build(self, draft: Draft, ctx: Ctx) -> Content:
        n = len(draft.text.split())
        if not 45 <= n <= 110:
            raise ValueError(f"text has {n} words; write 60-90")
        return Content(**draft.model_dump(), fact=ctx.subject)

    def topic(self, content: Content, ctx: Ctx) -> tuple[str, str | None]:
        return content.fact, content.title

    def speech(self, content: Content):
        return None, {"fact": (spoken(content.text), None)}

    def help_prompt(self, content: Content) -> str:
        return f"Fact: {content.title}\n{content.text}\n\ngist = the fact and its reason in 2 short sentences, the way you would tell a friend."

    def spoil(self, content: Content) -> Content:
        return content.model_copy(update={"text": "This is true because of magic. Scientists checked it on the Moon, where all animals "
                                                  "and plants come from. It happens every Tuesday, and only when nobody is looking at it."})


CATEGORY = CuriousFact()
