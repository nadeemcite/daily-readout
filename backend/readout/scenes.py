"""P4 animation registry: what each animation needs and how one is chosen.

Choice is code, not model:
  * Tech Word scene: topics.yaml term `animation:` > topic `scene:` > keyword match on the term (wishes)
    > the generic step-through. The model only fills the scene's labels (`tokens`) and step captions.
  * Word Wall art: the model picks a motif from MOTIFS (strict enum); fallback is a keyword match on the
    meaning, then a stable hash of the word.
  * Comic: the model's JSON script picks scene/prop/sfx/action from fixed enums; SVG comes from templates.
"""

from __future__ import annotations

import hashlib
import re

# ---------------------------------------------------------------- Tech Word
SCENES_3D = ("attention", "vectors", "chunks", "agent_loop", "layers", "pipeline", "sampling")
ANIMATIONS = ("kv_cache", "steps", *SCENES_3D)

# What the scene's labels (`tokens`, 3-8, each <= 16 chars) mean; used in the generator prompt.
SCENE_LABELS: dict[str, str] = {
    "kv_cache": "4-7 short tokens of an example sentence, in order",
    "attention": "4-7 words of a short example sentence, in order (the scene draws attention arcs between them)",
    "vectors": "5-8 single everyday words that get embedded (like puppy, dog, kitten, car, pizza), never phrases; the FIRST is the user's query, the next two are "
               "its closest matches, the rest are unrelated",
    "chunks": "4-6 short names of pieces the input is split into (chunks, sections or tokens), in reading order",
    "agent_loop": "3-5 short tool names the agent can call (e.g. search, calendar, calculator)",
    "layers": "4-6 short layer names, bottom to top (e.g. embeddings, attention, MLP, output)",
    "pipeline": "4-6 short stage names a request flows through, in order (e.g. client, rate limiter, cache, "
                "router, model, fallback)",
    "sampling": "4-7 candidate next tokens, most likely first",
}

# Keyword match for terms that are not in topics.yaml (a wish placed as the Tech Word).
SCENE_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("kv_cache", r"\bkv[- ]?cache"),
    ("sampling", r"temperature|top[- ]?[pk]\b|sampling|beam search|decod|logit|softmax"),
    ("vectors", r"embedding|vector|semantic|similarity|nearest|cosine|retriev|search|clustering"),
    ("chunks", r"chunk|token(?:iz|s\b)|split|context window|rerank|document|window"),
    ("agent_loop", r"agent|tool|react\b|function call|planner|memory|autonom|loop"),
    ("layers", r"lora|fine[- ]?tun|quantiz|layer|adapter|neural|weights|distill|backprop|gradient|training|dpo|rlhf"),
    ("pipeline", r"rate limit|router|routing|fallback|cache|streaming|pipeline|gateway|queue|latency|guardrail|eval|a/b"),
    ("attention", r"attention|transformer|encoder|decoder|positional|bert|gpt"),
)


def scene_for(term: str) -> str:
    """Keyword match for a free-text term (e.g. a wish); the generic step-through when nothing fits."""
    t = term.lower()
    return next((scene for scene, rx in SCENE_KEYWORDS if re.search(rx, t)), "steps")


def needs_labels(animation: str) -> bool:
    return animation == "kv_cache" or animation in SCENES_3D


# ---------------------------------------------------------------- Word Wall art
MOTIFS = ("magnifier", "sparkle", "rocket", "lightbulb", "sprout", "scales", "mountain", "storm", "heart",
          "clock", "puzzle", "megaphone", "shield")
MOTIF_HINTS: dict[str, str] = {
    "magnifier": "noticing, detail, searching, careful",
    "sparkle": "delight, brilliance, magic, beauty",
    "rocket": "speed, ambition, launch, energy",
    "lightbulb": "idea, insight, cleverness, understanding",
    "sprout": "growth, beginnings, nurture, improvement",
    "scales": "balance, fairness, judging, comparing",
    "mountain": "effort, persistence, challenge, achievement",
    "storm": "chaos, anger, trouble, intensity",
    "heart": "kindness, love, emotion, generosity",
    "clock": "time, patience, delay, brevity",
    "puzzle": "complexity, problems, fitting together, mystery",
    "megaphone": "speaking, announcing, persuading, loudness",
    "shield": "protection, courage, resilience, defence",
}
_MOTIF_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("clock", r"\btime|brief|short-lived|delay|late|patien|moment|temporar|fleeting|quick"),
    ("storm", r"anger|angry|chaos|violent|storm|furious|trouble|wild|fierce|turmoil|emotional release"),
    ("heart", r"kind|love|\bcare\b|caring|generous|affection|warm|compassion|feeling"),
    ("scales", r"balanc|fair|just|judg|compar|equal|weigh|decid|neutral"),
    ("shield", r"protect|defen|safe|courag|brave|resilien|guard|resist"),
    ("megaphone", r"speak|say|announc|persuad|loud|talk|express|words?\b|declar|argu"),
    ("mountain", r"effort|persist|difficult|hard|challeng|achiev|overcom|determin|climb"),
    ("sprout", r"grow|begin|start|develop|improv|nurtur|young|new\b|fresh"),
    ("lightbulb", r"idea|insight|clever|understand|realiz|smart|wise|think|knowledge"),
    ("puzzle", r"complex|confus|puzzl|mystery|problem|intricate|tangled"),
    ("rocket", r"fast|speed|ambiti|eager|energ|rapid|launch|bold"),
    ("sparkle", r"beaut|brillian|delight|magic|shin|bright|joy|cheer|happy"),
    ("magnifier", r"detail|careful|notice|search|exam|precise|thorough|look"),
)


def motif_for(word: str, meaning: str = "") -> str:
    """Deterministic fallback: keyword match on the meaning, else a stable hash of the word."""
    m = (meaning or "").lower()
    for motif, rx in _MOTIF_KEYWORDS:
        if re.search(rx, m):
            return motif
    return MOTIFS[int(hashlib.sha1(word.lower().encode()).hexdigest(), 16) % len(MOTIFS)]


# ---------------------------------------------------------------- Comic
COMIC_SCENES = ("kitchen", "classroom", "park", "night", "lab", "office", "space")
COMIC_PROPS = ("book", "laptop", "coffee", "lightbulb", "phone", "trophy", "umbrella", "pizza", "plant", "gift")
COMIC_ACTIONS = ("talk", "jump", "think", "wave", "run", "shrug")
