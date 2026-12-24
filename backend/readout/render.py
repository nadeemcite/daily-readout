"""Edition files and audio: load an edition, build its Phonon audio, and give the page its audio data.
The pages themselves are the Next.js app; it reads editions through api.py."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import ROOT
from .schema import Edition
from .speech import sentence_ids, spoken

CONTENT_DIR = ROOT / "content" / "editions"


def _merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_edition(path: Path) -> Edition:
    """Load and validate an edition. `"extends": "<date>"` deep-merges onto another edition file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if base := raw.pop("extends", None):
        base_raw = json.loads((path.parent / f"{base}.json").read_text(encoding="utf-8"))
        raw = _merge(base_raw, raw)
    return Edition.model_validate(raw)


def read_audio(ed: Edition) -> dict[str, Any] | None:
    """Client data for the Phonon Read-Aloud track, if one was built for the current script."""
    from . import tts

    if ed.read_aloud is None:
        return None
    m = tts.load_manifest(ed)
    if not m:
        return None
    words = ed.read_aloud.text.split(" ")
    return {
        "src": m["file"],
        "sentences": m["sentences"],
        "sentenceOf": sentence_ids(words),
        "weights": [max(1, len(spoken(w))) for w in words],
    }


def voice_data(ed: Edition) -> dict[str, Any]:
    """Every voice on the page is Phonon. `clips`: pre-built Word Wall clips (key -> file in the
    edition folder). `say`: the text behind each speak button, used only when a clip is missing:
    the page then asks the local audio server through POST /api/speak (never the browser voice)."""
    from . import tts

    say = {k: t for k, (t, _) in tts.clip_texts(ed).items()}
    if ed.read_aloud is not None:
        say["story"] = ed.read_aloud.speak
    gloss = {k: g.model_dump() for k, g in ed.read_aloud.glossary.items()} if ed.read_aloud else {}
    return {"clips": tts.load_clips(ed), "say": say, "gloss": gloss}


def build_audio(ed: Edition, force: bool = False) -> str:
    """Build the edition's Phonon audio (story track + clips); what is already built is reused."""
    from . import tts

    if not tts.settings()["enabled"]:
        return "disabled"
    if not tts.available():
        return "skipped: ptts or ffmpeg is not installed (the page asks the audio server instead)"
    story = ""
    if ed.read_aloud is not None:
        story = f"{tts.build_read_audio(ed, force=force)['duration']:.0f}s story + "
    return f"{story}{len(tts.build_clips(ed, force=force))} clips"
