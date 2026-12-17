"""P4 retrofit: give an existing edition its animation fields (word-art motif, Tech scene labels, comic
props/SFX/actions) with ONE small strict-JSON model call, without touching its text. The scene itself is
chosen in code (topics.yaml / keyword match); if the model's labels don't fit, the edition keeps the plain
step-through. Updates the DB row (editions.content) and the content JSON, so a re-render picks it up."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from pydantic import Field

from . import llm, picker, scenes
from .config import load_config
from .generator import Attempts, _ask, labels_ok
from .render import CONTENT_DIR
from .schema import Edition, Strict
from .store import Store


class PanelArt(Strict):
    prop: Literal[scenes.COMIC_PROPS] | None = None
    sfx: str | None = Field(default=None, max_length=14)
    action: Literal[scenes.COMIC_ACTIONS] = "talk"
    actor: Literal["pixel", "zara"]


class AnimateOut(Strict):
    illustration: Literal[scenes.MOTIFS]
    tokens: list[str] = Field(default=[], max_length=8)
    panels: list[PanelArt] = Field(default=[], max_length=3)


def scene_for_edition(ed: Edition) -> str:
    """Same order as the generator: a Tech Word wish -> keyword match; else topics.yaml term > topic > keyword."""
    t = ed.tech_word
    if t is None:
        return "steps"
    if ed.asked and ed.asked.placement == "tech_word":
        return scenes.scene_for(ed.asked.wish)
    for topic in picker.load_topics():
        if any(x["term"].lower() == t.term.lower() for x in topic["terms"]):
            term = next(x["term"] for x in topic["terms"] if x["term"].lower() == t.term.lower())
            return picker.animation_for(topic, term)
    return scenes.scene_for(t.term)


def prompt(ed: Edition, anim: str) -> str:
    w, t, c = ed.word_wall, ed.tech_word, ed.comic
    motifs = "; ".join(f"{k} ({v})" for k, v in scenes.MOTIF_HINTS.items())
    lines = [f'Word of the day: "{w.word}" = {w.meaning}. illustration = the animated art motif that best fits '
             f"the meaning, one of: {motifs}."]
    if t and scenes.needs_labels(anim):
        lines.append(f'Tech Word: "{t.term}" ({t.one_liner}). tokens = {scenes.SCENE_LABELS[anim]} (3-8 labels, '
                     f"each at most 16 characters); they label the objects in a 3D '{anim}' animation.")
    else:
        lines.append("tokens = [].")
    if c:
        strip = "\n".join(f"  panel {i + 1} ({p.scene}): " + " / ".join(f"{l.who}: {l.text}" for l in p.lines)
                          for i, p in enumerate(c.panels))
        lines.append(f"Comic strip:\n{strip}\npanels = one entry per panel ({len(c.panels)}): prop = one of "
                     + ", ".join(scenes.COMIC_PROPS) + " or null; sfx = a short sound effect like 'BOING!' (max 12 "
                     "characters) or null, at most two panels; action = one of " + ", ".join(scenes.COMIC_ACTIONS)
                     + "; actor = who does the action ('pixel' or 'zara').")
    else:
        lines.append("panels = [].")
    return "\n\n".join(lines)


def apply(ed: Edition, anim: str, out: AnimateOut) -> Edition:
    d = ed.model_dump(mode="json", exclude_none=True)
    d["word_wall"]["illustration"] = out.illustration
    if ed.tech_word is not None and ed.tech_word.animation != "kv_cache":
        if scenes.needs_labels(anim) and labels_ok(out.tokens):
            d["tech_word"].update(animation=anim, tokens=[x.strip() for x in out.tokens])
        else:
            d["tech_word"].update(animation="steps", tokens=[])
    if ed.comic and len(out.panels) == len(ed.comic.panels):
        for p, art in zip(d["comic"]["panels"], out.panels, strict=True):
            p.update({k: v for k, v in art.model_dump().items() if v is not None})
    return Edition.model_validate(d)


def animate(day: date, *, store: Store | None = None, transport: llm.Transport | None = None) -> tuple[Edition, dict[str, Any]]:
    st = store or Store.open()
    path = CONTENT_DIR / f"{day.isoformat()}.json"
    row = st.one("SELECT id, content FROM editions WHERE edition_date = ?", (day.isoformat(),))
    raw = row["content"] if row else None
    if raw is None and path.exists():
        raw = path.read_text(encoding="utf-8")
    if raw is None:
        raise FileNotFoundError(f"no edition for {day}")
    ed = Edition.model_validate(json.loads(raw) if isinstance(raw, str) else raw)
    anim = scene_for_edition(ed)
    cfg = load_config().get("llm", {})
    models = list(cfg.get("content_models") or ["deepseek-v4.1-flash", "kimi-k3"])
    n = len(ed.comic.panels) if ed.comic else 0

    def check(o: AnimateOut) -> None:
        if len(o.panels) != n:
            raise ValueError(f"panels must have exactly {n} entries")

    out, _ = _ask(AnimateOut, prompt(ed, anim), purpose="animate", temperature=0.3, max_tokens=800, day=day,
                  store=st, models=models, check=check, attempts=Attempts(), transport=transport)
    new = apply(ed, anim, out)
    body = new.model_dump_json(exclude_none=True)
    if row:
        st.run(f"UPDATE editions SET content = {st.json_param()} WHERE id = ?", (body, row["id"]))
        st.commit()
    if path.exists():
        path.write_text(json.dumps(new.model_dump(mode="json", exclude_none=True), indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
    return new, llm.usage(st, day)
