"""Read-Aloud audio with Phonon (Gradium) through the local `ptts` runtime.

Ollama's `phonon` package needs MLX (Apple Silicon only), so on the Linux/ARM server
the same Phonon checkpoint runs on the CPU through `ptts`. Free and fully local.

Each spoken sentence is synthesized on its own (and cached), then the clips are joined
with a short pause and encoded to MP3. The manifest stores where every sentence starts
and ends, so the page can highlight the words being read.

Output: data/audio/<date>/read-<hash>.mp3 + manifest.json (gitignored, rebuilt on demand).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import ROOT
from .config import load_config
from .schema import Edition
from .speech import sentences

AUDIO_DIR = ROOT / "data" / "audio"
CACHE_DIR = ROOT / "data" / "tts-cache"


def settings() -> dict[str, Any]:
    cfg = {"enabled": True, "model": None, "voice": "Hadley", "quant": "q8", "pause_ms": 300,
           "bitrate": "64k", "seed": 4242}
    cfg.update(load_config().get("tts") or {})
    return cfg


def available() -> bool:
    try:
        import ptts  # noqa: F401
    except ImportError:
        return False
    return shutil.which("ffmpeg") is not None


@lru_cache(maxsize=1)
def _engine():
    import ptts

    s = settings()
    return ptts.TTS(s["model"] or ptts.DEFAULT_MODEL, lang="en", quant=s["quant"],
                    voice_catalog=ptts.DEFAULT_VOICE_CATALOG)


def _key(*parts: Any) -> str:
    return hashlib.sha256("\x1f".join(map(str, parts)).encode()).hexdigest()[:16]


def _sentence_pcm(text: str):
    import numpy as np

    s = settings()
    path = CACHE_DIR / f"{_key(s['model'], s['quant'], s['voice'], s['seed'], text)}.npy"
    if path.exists():
        return np.load(path)
    pcm = _engine().synth(text, voice=s["voice"], seed=int(s["seed"])).astype("float32")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.npy")
    np.save(tmp, pcm)
    tmp.replace(path)
    return pcm


def manifest_path(date: str) -> Path:
    return AUDIO_DIR / date / "manifest.json"


def audio_id(ed: Edition) -> str:
    s = settings()
    return _key(s["model"], s["quant"], s["voice"], s["seed"], s["pause_ms"], s["bitrate"], ed.read_aloud.speak)


def load_manifest(ed: Edition) -> dict[str, Any] | None:
    """Manifest for this edition's current spoken script, or None if audio is missing/stale."""
    p = manifest_path(ed.date.isoformat())
    if not p.exists():
        return None
    m = json.loads(p.read_text())
    if m.get("id") != audio_id(ed) or not (p.parent / m["file"]).exists():
        return None
    return m


def build_read_audio(ed: Edition, force: bool = False) -> dict[str, Any]:
    """Synthesize the Read-Aloud script (skips work when nothing changed)."""
    import numpy as np

    if not force and (m := load_manifest(ed)):
        return m
    s = settings()
    engine = _engine()
    rate = engine.sample_rate
    pause = np.zeros(int(rate * s["pause_ms"] / 1000), dtype="float32")
    parts, timings, t = [], [], 0.0
    for i, sent in enumerate(sentences(ed.read_aloud.speak)):
        pcm = _sentence_pcm(sent)
        if i:
            parts.append(pause)
            t += len(pause) / rate
        timings.append([round(t, 3), round(t + len(pcm) / rate, 3)])
        parts.append(pcm)
        t += len(pcm) / rate
    audio = np.concatenate(parts)
    pcm16 = (np.clip(audio, -1, 1) * 32767).astype("<i2")

    out_dir = AUDIO_DIR / ed.date.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    aid = audio_id(ed)
    name = f"read-{aid[:10]}.mp3"
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "read.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm16.tobytes())
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav),
                        "-ac", "1", "-b:a", s["bitrate"], str(out_dir / name)], check=True)
    for old in out_dir.glob("read-*.mp3"):
        if old.name != name:
            old.unlink()
    m = {"id": aid, "file": name, "voice": s["voice"], "duration": round(t, 3), "sentences": timings}
    manifest_path(ed.date.isoformat()).write_text(json.dumps(m, indent=1))
    return m
