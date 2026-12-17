"""On-demand Phonon speech from the local audio server (~/projects/audio-server).

Everything the edition says is pre-built by `tts.py` when the edition is rendered. This module is
only for text the browser asks for that has no pre-built clip: the page calls POST /api/speak, and
the app forwards the text here. The server runs the same Phonon model (OpenAI-style
`POST /v1/audio/speech`), and readout sends its own voice and seed so the voices match.

URL: env READOUT_AUDIO_SERVER_URL > config tts.server_url > http://127.0.0.1:8430.
Token: only sent when the URL is not on this machine (secret `audio_server_token`); the server
doesn't need one for direct localhost calls. The browser never sees the URL or the token.
Results are cached in data/audio/ondemand/ by text + voice settings.
"""

from __future__ import annotations

import ipaddress
import json
import os
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from . import tts

DEFAULT_URL = "http://127.0.0.1:8430"
CACHE = tts.AUDIO_DIR / "ondemand"
MAX_CHARS = 2000
TIMEOUT_S = 180  # a CPU Phonon run on a long paragraph takes a while


class AudioServerError(Exception):
    def __init__(self, msg: str, status: int = 503):
        super().__init__(msg)
        self.status = status


def server_url() -> str:
    url = os.environ.get("READOUT_AUDIO_SERVER_URL") or tts.settings().get("server_url") or DEFAULT_URL
    return str(url).rstrip("/")


def _is_local(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@lru_cache(maxsize=1)
def _token() -> str | None:
    from .secrets import get_secret

    try:
        v = get_secret("audio_server_token", required=False)
    except Exception:  # noqa: BLE001 - missing secret config means no token
        return None
    return str(v) if v else None


def cache_path(text: str) -> Path:
    s = tts.settings()
    return CACHE / f"{tts._key('phonon', s['voice'], s['seed'], s['bitrate'], text)}.mp3"


def _post(url: str, body: dict, headers: dict[str, str]) -> bytes:
    """One HTTP call (replaced in tests)."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:  # noqa: S310 - URL comes from our config
        return r.read()


def speak(text: str) -> bytes:
    """MP3 bytes of `text` in the edition's Phonon voice (cached)."""
    text = " ".join(text.split())
    if not 1 <= len(text) <= MAX_CHARS:
        raise AudioServerError(f"text must be 1-{MAX_CHARS} characters", 400)
    path = cache_path(text)
    if path.exists():
        return path.read_bytes()
    s = tts.settings()
    base = server_url()
    headers = {"Content-Type": "application/json", "Accept": "audio/mpeg"}
    if not _is_local(base):
        if not (tok := _token()):
            raise AudioServerError("audio server token is not configured")
        headers["Authorization"] = f"Bearer {tok}"
    body = {"input": text, "model": "phonon", "voice": s["voice"], "seed": int(s["seed"]),
            "response_format": "mp3"}
    try:
        data = _post(f"{base}/v1/audio/speech", body, headers)
    except urllib.error.HTTPError as e:
        raise AudioServerError("audio server is busy" if e.code == 429 else f"audio server error {e.code}",
                               429 if e.code == 429 else 502) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise AudioServerError("audio server is not reachable") from None
    if len(data) < 100:
        raise AudioServerError("audio server returned no audio", 502)
    CACHE.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return data
