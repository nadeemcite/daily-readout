"""P4: animation choice (code, not model), schema fields, generator fallbacks, retrofit, rendering and assets."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest
from pydantic import ValidationError
from test_p2 import BANK, LOG, Fake, st  # noqa: F401  (st is a fixture)

from readout import generator, picker, render, scenes, wordbank
from readout.config import ROOT
from readout.schema import Panel, TechWord

SAMPLES = sorted((ROOT / "content" / "editions").glob("*.json"))


# ---------------------------------------------------------------- choosing animations
def test_scene_for_keywords_and_fallback():
    assert scenes.scene_for("Self-Attention") == "attention"
    assert scenes.scene_for("vector database") == "vectors"
    assert scenes.scene_for("What is RLHF") == "layers"
    assert scenes.scene_for("Why do cats purr?") == "steps"


def test_every_topic_term_resolves_to_a_known_animation():
    seen = set()
    for topic in picker.load_topics():
        assert topic.get("scene") in scenes.ANIMATIONS, topic["id"]
        for t in topic["terms"]:
            a = picker.animation_for(topic, t["term"])
            assert a in scenes.ANIMATIONS
            seen.add(a)
    tf = next(t for t in picker.load_topics() if any(x["term"] == "KV Cache" for x in t["terms"]))
    assert picker.animation_for(tf, "KV Cache") == "kv_cache"
    assert set(scenes.SCENES_3D) <= seen  # every 3D template is used by some term


def test_motif_for_is_deterministic_and_valid():
    assert scenes.motif_for("x", "to investigate the details") == "magnifier"
    for w in ("lumen", "quorum", "zenith", "candor"):
        m = scenes.motif_for(w, "")
        assert m in scenes.MOTIFS and m == scenes.motif_for(w, "")


# ---------------------------------------------------------------- schema
def _tech(**kw):
    base = dict(term="T", expansion="e", one_liner="o", analogy="a", interview_line="i", animation="attention",
                tokens=["a", "b", "c"], steps=[{"label": f"s{i}", "caption": "c"} for i in range(3)], facts=[])
    return {**base, **kw}


def test_tech_scene_needs_labels():
    assert TechWord.model_validate(_tech()).animation == "attention"
    for bad in (dict(tokens=["a", "b"]), dict(tokens=["a", "b", "x" * 19]), dict(animation="spin")):
        with pytest.raises(ValidationError):
            TechWord.model_validate(_tech(**bad))
    assert TechWord.model_validate(_tech(animation="steps", tokens=[])).animation == "steps"


def test_panel_new_fields_optional_and_strict():
    p = Panel.model_validate({"scene": "park", "lines": [{"who": "zara", "text": "Hi"}], "mood": {}})
    assert p.action == "talk" and p.actor == "zara" and p.prop is None and p.sfx is None
    p = Panel.model_validate({"scene": "space", "lines": [{"who": "zara", "text": "Hi"}], "mood": {},
                              "prop": "gift", "sfx": " BOING! ", "action": "jump", "actor": "pixel"})
    assert (p.prop, p.sfx, p.action, p.actor) == ("gift", "BOING!", "jump", "pixel")
    for bad in ({"prop": "sword"}, {"action": "fly"}, {"sfx": "x" * 15}, {"scene": "moon"}):
        with pytest.raises(ValidationError):
            Panel.model_validate({"scene": "park", "lines": [{"who": "zara", "text": "Hi"}], "mood": {}, **bad})


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_existing_editions_still_validate(path):
    assert render.load_edition(path).word_wall.illustration in scenes.MOTIFS


# ---------------------------------------------------------------- generator
class Tweak(Fake):
    """The P2 fake writer, with the tech tokens / word illustration overridden."""

    def __init__(self, tokens=None, illustration=None):
        super().__init__()
        self.tokens, self.illustration = tokens, illustration

    def __call__(self, body):
        r = super().__call__(body)
        out = json.loads(r["message"]["content"])
        if "tech" in out:
            if self.tokens is not None:
                out["tech"]["tokens"] = self.tokens
            if self.illustration:
                out["word"]["illustration"] = self.illustration
            out["comic"]["panels"][1] = {**out["comic"]["panels"][1], "prop": "pizza", "sfx": "NOM!", "action": "jump",
                                         "actor": "pixel"}
        r["message"]["content"] = json.dumps(out)
        return r


def test_generator_prompt_asks_for_scene_labels_and_art(st):
    wordbank.import_bank(st, BANK, LOG)
    fake = Tweak(illustration="storm")
    ed = generator.generate(date(2026, 12, 18), store=st, transport=fake).edition
    prompt = fake.calls[0]["messages"][1]["content"]
    assert "3D 'attention' animation" in prompt and "illustration" in prompt and "sfx" in prompt
    assert ed.tech_word.animation == "attention" and ed.tech_word.tokens == ["The", "cat", "sat", "down"]
    assert ed.word_wall.illustration == "storm"
    p = ed.comic.panels[1]
    assert (p.prop, p.sfx, p.action, p.actor) == ("pizza", "NOM!", "jump", "pixel")


def test_generator_falls_back_to_steps_on_bad_labels_and_picks_a_motif(st):
    wordbank.import_bank(st, BANK, LOG)
    ed = generator.generate(date(2026, 12, 18), store=st, transport=Tweak(tokens=["only", "two"])).edition
    assert ed.kind == "regular" and ed.tech_word.animation == "steps" and ed.tech_word.tokens == []
    assert ed.word_wall.illustration == scenes.motif_for(ed.word_wall.word, ed.word_wall.meaning)


# ---------------------------------------------------------------- rendering + assets
def test_page_has_art_for_every_choice():
    """The generator may pick any of these, so the Next.js page needs an SVG for each."""
    art = (ROOT.parent / "frontend/src/components/day/art.ts").read_text(encoding="utf-8")

    def keys(name):
        return set(json.loads(re.search(rf"export const {name}: [^=]+= (\{{.*?\n\}});", art, re.S).group(1)))

    assert keys("WORD_ART") == set(scenes.MOTIFS)
    assert keys("BACKDROP") == set(scenes.COMIC_SCENES) and keys("PROP") == set(scenes.COMIC_PROPS)
    assert keys("PIXEL") == keys("ZARA") == {"happy", "proud", "worried", "shocked", "smug"}
