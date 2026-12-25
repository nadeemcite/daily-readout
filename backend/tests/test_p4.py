"""P4: animation choice (code, not model), schema fields, rendering and assets."""

from __future__ import annotations

import json
import re

import pytest
from pydantic import ValidationError

from readout import render, scenes
from readout.categories.tech_word import animation_for, topics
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
    for topic in topics():
        assert topic.get("scene") in scenes.ANIMATIONS, topic["id"]
        for t in topic["terms"]:
            a = animation_for(t["term"])
            assert a in scenes.ANIMATIONS
            seen.add(a)
    assert animation_for("KV Cache") == "kv_cache"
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


# ---------------------------------------------------------------- rendering + assets
def test_page_has_art_for_every_choice():
    """The generator may pick any of these, so the Next.js page needs an SVG for each."""
    art = (ROOT.parent / "frontend/src/components/day/art.ts").read_text(encoding="utf-8")

    def keys(name):
        return set(json.loads(re.search(rf"export const {name}: [^=]+= (\{{.*?\n\}});", art, re.S).group(1)))

    assert keys("WORD_ART") == set(scenes.MOTIFS)
    assert keys("BACKDROP") == set(scenes.COMIC_SCENES) and keys("PROP") == set(scenes.COMIC_PROPS)
    assert keys("PIXEL") == keys("ZARA") == {"happy", "proud", "worried", "shocked", "smug"}


def test_3d_scenes_load_only_near_the_screen_and_respect_reduced_motion():
    src = ROOT.parent / "frontend/src"
    tech = (src / "components/day/Tech.tsx").read_text(encoding="utf-8")
    assert 'import("@/tech3d/main.js")' in tech and 'from "@/tech3d' not in tech and "reducedMotion()" in tech
    table = re.search(r"SCENES = \{(.+?)\}", (src / "tech3d/scenes.js").read_text(encoding="utf-8")).group(1)
    assert {x.split(":")[0].strip() for x in table.split(",")} == set(scenes.SCENES_3D)
