"""Render edition JSON → static HTML (site/e/YYYY-MM-DD/index.html)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from markupsafe import Markup, escape
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import ROOT
from .config import load_config
from .puzzles import word_search
from .schema import Edition
from .speech import bare, sentence_ids, spoken

CONTENT_DIR = ROOT / "content" / "editions"
TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"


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


def build_context(ed: Edition) -> dict[str, Any]:
    pz = ed.puzzle
    grid, placed = word_search([w.word for w in pz.word_search], pz.grid_size, seed=ed.date.isoformat())
    client = {
        "date": ed.date.isoformat(),
        "word": ed.word_wall.word,
        "words": [p.word for p in placed],
        "quiz": [q.model_dump() for q in pz.quiz],
        "spot": [s.model_dump() for s in pz.spot_the_wrong_word],
        "tokens": ed.tech_word.tokens if ed.tech_word else [],
        "steps": [s.model_dump() for s in ed.tech_word.steps] if ed.tech_word else [],
        "scene": ed.tech_word.animation if ed.tech_word else None,
        "mega": [q.model_dump() for q in ed.sunday.mega_quiz] if ed.sunday else [],
        "readAudio": read_audio(ed),
        **voice_data(ed),
    }
    return {"e": ed, "grid": grid, "client_json": json.dumps(client, ensure_ascii=False).replace("</", "<\\/")}


def highlight(text: str, word: str) -> Markup:
    """Escape text, then wrap case-insensitive occurrences of `word` in <mark>."""
    safe = str(escape(text))
    return Markup(re.sub(rf"(?i)\b({re.escape(word)})\b", r"<mark>\1</mark>", safe))


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    env.filters["highlight"] = highlight
    env.filters["bare"] = bare
    env.filters["longdate"] = lambda d: d.strftime("%A, %-d %B %Y")
    env.globals["asset"] = asset
    return env


def asset(path: str) -> str:
    """URL for a static asset with a content hash, so browsers/Cloudflare never serve a stale copy."""
    digest = hashlib.sha256((STATIC / path).read_bytes()).hexdigest()[:10]
    return f"/assets/{path}?v={digest}"


def render_edition(ed: Edition, out_dir: Path) -> Path:
    html = _env().get_template("edition.html.j2").render(**build_context(ed))
    dest = out_dir / "e" / ed.date.isoformat() / "index.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html, encoding="utf-8")
    from . import tts

    src_dir = tts.AUDIO_DIR / ed.date.isoformat()
    if (audio := read_audio(ed)):
        shutil.copy2(src_dir / audio["src"], dest.parent / audio["src"])
    clips = set(tts.load_clips(ed).values())
    for name in clips:
        shutil.copy2(src_dir / name, dest.parent / name)
    for old in dest.parent.glob("clip-*.mp3"):
        if old.name not in clips:
            old.unlink()
    if ed.sunday and ed.sunday.cover_image:  # P5: the weekly OpenAI cover (cached in data/covers)
        from .sunday import cover_file

        if (src := cover_file(ed)) is not None:
            shutil.copy2(src, dest.parent / f"cover{src.suffix}")
    return dest


def render_all(paths: list[str] | None = None, audio: bool = False) -> list[Path]:
    """Render editions to static HTML. With audio=True, (re)build missing Phonon audio (story + clips) first."""
    out_dir = ROOT / load_config()["site"]["out_dir"]
    files = [Path(p) for p in paths] if paths else sorted(CONTENT_DIR.glob("*.json"))
    if (out_dir / "assets").exists():
        shutil.rmtree(out_dir / "assets")
    shutil.copytree(STATIC, out_dir / "assets")
    eds = [load_edition(f) for f in files]
    if audio:
        from . import tts

        if tts.settings()["enabled"] and tts.available():
            for ed in eds:
                if ed.read_aloud is not None:
                    tts.build_read_audio(ed)
                tts.build_clips(ed)
        else:
            print("tts: skipped (disabled, or ptts/ffmpeg not installed); the page asks the audio server instead")
    outs = [render_edition(ed, out_dir) for ed in eds]
    index = _env().get_template("index.html.j2").render(editions=sorted(eds, key=lambda e: e.date, reverse=True))
    (out_dir / "index.html").write_text(index, encoding="utf-8")
    outs.append(out_dir / "index.html")
    return outs
