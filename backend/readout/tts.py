"""Read-Aloud audio with Phonon (Gradium) through the local `ptts` runtime.

Ollama's `phonon` package needs MLX (Apple Silicon only), so on the Linux/ARM server
the same Phonon checkpoint runs on the CPU through `ptts`. Free and fully local.

Each spoken sentence is synthesized on its own (and cached), then the clips are joined
with a short pause and encoded to MP3. The manifest stores where every sentence starts
and ends, so the page can highlight the words being read.

Output: data/audio/<date>/read-<hash>.mp3 + manifest.json (gitignored, rebuilt on demand),
plus the Word Wall clips data/audio/<date>/clip-<hash>.mp3. Every voice on the page is Phonon;
text that isn't known at render time goes to the local audio server (see audio_server.py).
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


def _track_id(speak: str) -> str:
    s = settings()
    return _key(s["model"], s["quant"], s["voice"], s["seed"], s["pause_ms"], s["bitrate"], speak)


def audio_id(ed: Edition) -> str:
    return _track_id(ed.read_aloud.speak)


def load_manifest(ed: Edition) -> dict[str, Any] | None:
    """Manifest for this edition's current spoken script, or None if audio is missing/stale."""
    return load_track(ed.read_aloud.speak, AUDIO_DIR / ed.date.isoformat())


def load_track(speak: str, out_dir: Path) -> dict[str, Any] | None:
    p = out_dir / "manifest.json"
    if not p.exists():
        return None
    m = json.loads(p.read_text())
    if m.get("id") != _track_id(speak) or not (p.parent / m["file"]).exists():
        return None
    return m


def build_read_audio(ed: Edition, force: bool = False) -> dict[str, Any]:
    """Synthesize the Read-Aloud script (skips work when nothing changed)."""
    return build_track(ed.read_aloud.speak, AUDIO_DIR / ed.date.isoformat(), force)


def build_track(speak: str, out_dir: Path, force: bool = False) -> dict[str, Any]:
    import numpy as np

    if not force and (m := load_track(speak, out_dir)):
        return m
    s = settings()
    engine = _engine()
    rate = engine.sample_rate
    pause = np.zeros(int(rate * s["pause_ms"] / 1000), dtype="float32")
    parts, timings, t = [], [], 0.0
    for i, sent in enumerate(sentences(speak)):
        pcm = _sentence_pcm(sent)
        if i:
            parts.append(pause)
            t += len(pause) / rate
        timings.append([round(t, 3), round(t + len(pcm) / rate, 3)])
        parts.append(pcm)
        t += len(pcm) / rate
    audio = np.concatenate(parts)

    out_dir.mkdir(parents=True, exist_ok=True)
    aid = _track_id(speak)
    name = f"read-{aid[:10]}.mp3"
    _write_mp3(audio, rate, out_dir / name)
    for old in out_dir.glob("read-*.mp3"):
        if old.name != name:
            old.unlink()
    m = {"id": aid, "file": name, "voice": s["voice"], "duration": round(t, 3), "sentences": timings}
    (out_dir / "manifest.json").write_text(json.dumps(m, indent=1))
    return m


def _write_mp3(audio, rate: int, dest: Path, tempo: float | None = None) -> None:
    """float PCM -> MP3 via ffmpeg; `tempo` < 1 slows speech down without changing the pitch."""
    import numpy as np

    pcm16 = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "in.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm16.tobytes())
        tmp = dest.with_suffix(".tmp.mp3")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav)]
        if tempo:
            cmd += ["-af", f"atempo={tempo}"]
        subprocess.run([*cmd, "-ac", "1", "-b:a", settings()["bitrate"], str(tmp)], check=True)
        tmp.replace(dest)


# ---------------------------------------------------------------- short clips (Word Wall)
# Every voice on the page is Phonon: besides the story track, each word the page can say
# gets its own pre-built clip. Clip names are content hashes, so a clip is rebuilt only when
# its text or the voice settings change.
SLOW_TEMPO = 0.65  # "Slowly": the same Phonon clip, stretched (ffmpeg atempo keeps the pitch)


def clip_texts(ed: Edition) -> dict[str, tuple[str, float | None]]:
    """Client key -> (spoken text, tempo) for every short clip this edition needs."""
    from .speech import spoken

    w = ed.word_wall
    out: dict[str, tuple[str, float | None]] = {
        "word": (f"{spoken(w.word)}.", None),
        "wordSlow": (f"{spoken(w.word)}.", SLOW_TEMPO),
    }
    for i, ex in enumerate(w.examples):
        out[f"ex{i}"] = (spoken(ex), None)
    if ed.read_aloud is not None:  # tap any story word to hear it (key = speech.bare, same as data-w)
        from .speech import story_words

        for k, shown in story_words(ed.read_aloud.text).items():
            out[f"w:{k}"] = (f"{spoken(shown)}.", None)
    return out


def clip_name(text: str, tempo: float | None) -> str:
    s = settings()
    return f"clip-{_key(s['model'], s['quant'], s['voice'], s['seed'], s['bitrate'], tempo or 1, text)[:12]}.mp3"


def load_clips(ed: Edition) -> dict[str, str]:
    """Client key -> clip file name, for the clips that are already built."""
    return built_clips(clip_texts(ed), AUDIO_DIR / ed.date.isoformat())


def built_clips(texts: dict[str, tuple[str, float | None]], out_dir: Path) -> dict[str, str]:
    names = {k: clip_name(t, tempo) for k, (t, tempo) in texts.items()}
    return {k: n for k, n in names.items() if (out_dir / n).exists()}


def build_clips(ed: Edition, force: bool = False) -> dict[str, str]:
    return build_clip_files(clip_texts(ed), AUDIO_DIR / ed.date.isoformat(), force)


def build_clip_files(texts: dict[str, tuple[str, float | None]], out_dir: Path, force: bool = False) -> dict[str, str]:
    """Synthesize the missing clips (sentence PCM is cached, so rebuilds are cheap); drop the ones no longer used."""
    import numpy as np

    out_dir.mkdir(parents=True, exist_ok=True)
    rate = _engine().sample_rate
    names: dict[str, str] = {}
    for k, (text, tempo) in texts.items():
        name = names[k] = clip_name(text, tempo)
        if force or not (out_dir / name).exists():
            pcm = np.concatenate([_sentence_pcm(s) for s in sentences(text)] or [_sentence_pcm(text)])
            _write_mp3(pcm, rate, out_dir / name, tempo)
    for old in out_dir.glob("clip-*.mp3"):
        if old.name not in names.values():
            old.unlink()
    return names
