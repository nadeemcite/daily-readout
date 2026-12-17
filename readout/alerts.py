"""Alerts, run status and the arm switch for the P5 automation.

Alerts are for Bob (Raghav relays them). Nothing here ever contacts Nadeem: no email, DM, push or SMS.

  data/alerts.jsonl     one JSON object per alert (append-only, ack rewrites the file atomically)
  data/status.json      last run of every step, armed flag, next fire times, unacknowledged count
  data/automation.json  {"armed": false} until `readout automation arm` (the timer no-ops while disarmed)

Messages are scrubbed: edition tokens, bearer tokens and ?t= link parameters never reach these files.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets as pysecrets
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import ROOT

DATA = ROOT / "data"
ALERTS = DATA / "alerts.jsonl"
STATUS = DATA / "status.json"
ARM = DATA / "automation.json"
LOCK = DATA / "automation.lock"

_SCRUB = [
    (re.compile(r"([?&]t=)[^&\s\"']+"), r"\1***"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1***"),
    (re.compile(r"(?i)((?:token|api[_-]?key|authorization)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"), r"\1***"),
    (re.compile(r"\b(?:sk|ghp|gho|github_pat)[-_][A-Za-z0-9_\-]{8,}"), "***"),
    (re.compile(r"postgres(?:ql)?://\S+"), "postgres://***"),
]


def now() -> datetime:
    return datetime.now(timezone.utc)


def scrub(text: str) -> str:
    out = str(text)
    for k in ("READOUT_EDITION_TOKEN", "READOUT_TODOIST_TOKEN", "READOUT_OPENAI_API_KEY", "READOUT_GITHUB_TOKEN"):
        v = os.environ.get(k)
        if v and len(v) >= 6:
            out = out.replace(v, "***")
    for rx, rep in _SCRUB:
        out = rx.sub(rep, out)
    return out[:800]


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


@contextmanager
def locked(path: Path | None = None) -> Iterator[None]:
    """Process-wide lock (daily job, commit-3 thread and CLI never touch git/state at the same time)."""
    p = path or LOCK
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


# ---------------------------------------------------------------- alerts
def alert(source: str, message: str, *, level: str = "error", day: Any = None, path: Path | None = None) -> dict[str, Any]:
    p = path or ALERTS
    a = {
        "id": f"{now():%Y%m%dT%H%M%S}-{pysecrets.token_hex(2)}",
        "at": now().isoformat(timespec="seconds"),
        "level": level, "source": source,
        "date": str(day) if day else None,
        "message": scrub(message),
        "for": "bob", "ack": False,
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(a, ensure_ascii=False) + "\n")
    os.chmod(p, 0o600)
    return a


def read_alerts(path: Path | None = None, *, include_acked: bool = False) -> list[dict[str, Any]]:
    p = path or ALERTS
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                a = json.loads(line)
            except json.JSONDecodeError:
                continue
            if include_acked or not a.get("ack"):
                out.append(a)
    return out


def ack(ids: list[str] | None = None, *, all_: bool = False, path: Path | None = None) -> int:
    """Mark alerts acknowledged (by id, or all). Returns how many changed."""
    p = path or ALERTS
    rows = read_alerts(p, include_acked=True)
    n = 0
    for a in rows:
        if not a.get("ack") and (all_ or a["id"] in (ids or [])):
            a.update(ack=True, acked_at=now().isoformat(timespec="seconds"))
            n += 1
    if n:
        _write_atomic(p, "".join(json.dumps(a, ensure_ascii=False) + "\n" for a in rows))
    return n


# ---------------------------------------------------------------- status
def read_status(path: Path | None = None) -> dict[str, Any]:
    p = path or STATUS
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def update_status(patch: dict[str, Any], *, path: Path | None = None, alerts_path: Path | None = None) -> dict[str, Any]:
    s = read_status(path)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k].update(v)
        else:
            s[k] = v
    s["updated_at"] = now().isoformat(timespec="seconds")
    s["unacked_alerts"] = len(read_alerts(alerts_path))
    _write_atomic(path or STATUS, json.dumps(s, ensure_ascii=False, indent=2, default=str) + "\n")
    return s


# ---------------------------------------------------------------- arm switch
def armed(path: Path | None = None) -> bool:
    try:
        return bool(json.loads((path or ARM).read_text(encoding="utf-8")).get("armed"))
    except (OSError, json.JSONDecodeError):
        return False


def set_armed(on: bool, *, path: Path | None = None) -> None:
    _write_atomic(path or ARM, json.dumps({"armed": on, "changed_at": now().isoformat(timespec="seconds")}) + "\n")
