"""P4: animation choice (code, not model), schema fields, generator fallbacks, retrofit, rendering and assets."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest
from pydantic import ValidationError
from test_p2 import BANK, LOG, Fake, st  # noqa: F401  (st is a fixture)

from readout import animate, generator, picker, render, scenes, wordbank
from readout.config import ROOT
from readout.schema import Edition, Panel, TechWord

STATIC = ROOT / "static"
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
def test_existing_editions_still_validate_and_render(path, tmp_path):
    ed = render.load_edition(path)
    html = render.render_edition(ed, tmp_path).read_text()
    assert f"art-{ed.word_wall.illustration}" in html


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


def test_animate_retrofit_updates_db_and_file(st, tmp_path, monkeypatch):
    wordbank.import_bank(st, BANK, LOG)
    day = date(2026, 12, 18)
    generator.generate(day, store=st, transport=Tweak(tokens=["x", "y"]))  # lands on steps
    monkeypatch.setattr(animate, "CONTENT_DIR", generator.CONTENT_DIR)

    def answer(body):
        user = body["messages"][1]["content"]
        assert "3D 'attention' animation" in user and "panel 3" in user
        out = {"illustration": "rocket", "tokens": ["The", "cat", "sat", "on", "mat"],
               "panels": [{"prop": None, "sfx": None, "action": "talk", "actor": "zara"},
                          {"prop": "book", "sfx": "WHOOSH!", "action": "run", "actor": "pixel"},
                          {"prop": None, "sfx": None, "action": "shrug", "actor": "zara"}]}
        return {"message": {"content": json.dumps(out)}, "prompt_eval_count": 50, "eval_count": 40, "done_reason": "stop"}

    ed, usage = animate.animate(day, store=st, transport=answer)
    assert ed.tech_word.animation == "attention" and ed.tech_word.tokens[-1] == "mat"
    assert ed.word_wall.illustration == "rocket" and ed.comic.panels[1].sfx == "WHOOSH!"
    row = st.one("SELECT content FROM editions WHERE edition_date = ?", (day.isoformat(),))
    db = json.loads(row["content"]) if isinstance(row["content"], str) else row["content"]
    assert db["tech_word"]["animation"] == "attention"
    assert json.loads((generator.CONTENT_DIR / f"{day}.json").read_text())["word_wall"]["illustration"] == "rocket"
    assert usage["calls"] >= 1


def test_animate_keeps_steps_when_labels_do_not_fit(st):
    wordbank.import_bank(st, BANK, LOG)
    ed = generator.generate(date(2026, 12, 18), store=st, transport=Tweak()).edition
    out = animate.AnimateOut(illustration="clock", tokens=["one"], panels=[])
    new = animate.apply(ed, "attention", out)
    assert new.tech_word.animation == "steps" and new.word_wall.illustration == "clock"
    assert [p.action for p in new.comic.panels] == [p.action for p in ed.comic.panels]  # panel count mismatch: untouched


# ---------------------------------------------------------------- rendering + assets
def _sample() -> dict:
    return json.loads((ROOT / "content" / "editions" / "2026-12-16.json").read_text())


def test_every_motif_and_comic_template_renders(tmp_path):
    d = _sample()
    for i, m in enumerate(scenes.MOTIFS):
        d["word_wall"]["illustration"] = m
        sc = scenes.COMIC_SCENES[i % len(scenes.COMIC_SCENES)]
        prop = scenes.COMIC_PROPS[i % len(scenes.COMIC_PROPS)]
        act = scenes.COMIC_ACTIONS[i % len(scenes.COMIC_ACTIONS)]
        for p in d["comic"]["panels"]:
            p.update(scene=sc, prop=prop, action=act, actor="pixel", sfx="ZAP!")
        html = render.render_edition(Edition.model_validate(d), tmp_path / m).read_text()
        art = re.search(r'<div class="word-art art-(\w+)"[^>]*>(.*?)</div>', html, re.S)
        assert art and art.group(1) == m and art.group(2).count("<path") + art.group(2).count("<circle") >= 2
        assert f"scene-{sc}" in html and 'class="bd"' in html and f"prop-{prop}" in html
        assert f"act-{act}" in html and "ZAP!" in html


def test_scene_markup_lazy_and_self_hosted(tmp_path):
    d = _sample()
    d["tech_word"].update(animation="vectors", tokens=["a", "b", "c", "d"])
    d["tech_word"]["steps"] = [{"label": f"s{i}", "caption": "c"} for i in range(4)]
    html = render.render_edition(Edition.model_validate(d), tmp_path).read_text()
    assert re.search(r'id="scene3d" data-scene="vectors" data-src="/assets/js/tech3d\.js\?v=[0-9a-f]{10}"', html)
    assert 'id="steps-row"' in html  # the step chips stay as controls and as the no-WebGL fallback
    assert '"scene": "vectors"' in html
    assert "<script" in html and "tech3d.js\"></script>" not in html  # never loaded eagerly
    for url in re.findall(r'(?:<script[^>]+src|<link[^>]+href|<img[^>]+src|<source[^>]+src)="(https?://[^"]+)"', html):
        pytest.fail(f"external asset {url}")
    d["tech_word"].update(animation="steps", tokens=[])
    assert "scene3d" not in render.render_edition(Edition.model_validate(d), tmp_path / "s").read_text()


def test_bundle_is_self_contained_and_licensed():
    js = (STATIC / "js" / "tech3d.js").read_text(encoding="utf-8")
    assert "export{" in js and "mount" in js and "SPDX-License-Identifier: MIT" in js
    for name in scenes.SCENES_3D:
        assert name in js
    urls = set(re.findall(r"https?://[\w./-]+", js))
    assert urls <= {"http://www.w3.org/1999/xhtml"}, urls  # namespace string only, nothing is fetched
    src = json.loads((ROOT.parent / "frontend" / "package.json").read_text())  # sources live in the Next app now
    assert src["dependencies"]["three"] and "esbuild" in src["scripts"]["bundle-legacy-3d"]


def test_frontend_lazy_loads_and_respects_reduced_motion():
    js = (STATIC / "js" / "edition.js").read_text(encoding="utf-8")
    assert "import(box.dataset.src)" in js and 'rootMargin: "300px"' in js and "box.remove()" in js
    assert "setInterval(tick, 5000)" in js
    css = (STATIC / "css" / "edition.css").read_text(encoding="utf-8")
    assert re.search(r"prefers-reduced-motion: reduce\)\s*\{\s*\*, \*::before, \*::after \{ animation: none", css)
    assert ".strip.anim .panel" in css  # reveal only when JS opted in (skipped under reduced motion)
    main = (ROOT.parent / "frontend" / "src" / "tech3d" / "main.js").read_text(encoding="utf-8")
    assert "reduced" in main and "IntersectionObserver" in main and "document.hidden" in main
