"""Todoist: one "📰 Reading Task" per edition in Nadeem's Inbox (API v1, token from secret todoist_token).

  content      "📰 Reading Task"
  description  the edition link (with the login token when automation.todoist.link_with_token)
  labels       ["reading"]
  due          01:30 local time the next day (zone of that date), sent as UTC due_datetime
  reminder     22:30 local the same evening, best effort (time reminders need Todoist Pro)

Idempotent: data/todoist.json maps edition date -> task id; before creating, existing open tasks with the
label are checked for this edition's URL. The token and the description are never printed or logged;
--dry-run shows the payload with the link token masked. Wishes have no Todoist path.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Callable

from . import ROOT
from .alerts import _write_atomic, scrub
from .config import load_config
from .schedule import due_utc

API = "https://api.todoist.com/api/v1"
STATE = ROOT / "data" / "todoist.json"

# transport(method, path, body|None) -> parsed JSON (dict); raises TodoistError
Transport = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]


class TodoistError(RuntimeError):
    pass


def settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    t = ((cfg or load_config()).get("automation") or {}).get("todoist") or {}
    return {"enabled": bool(t.get("enabled", True)), "content": t.get("content", "📰 Reading Task"),
            "label": t.get("label", "reading"), "due_local": t.get("due_local", "01:30"),
            "reminder_local": t.get("reminder_local"), "link_with_token": bool(t.get("link_with_token", True))}


def _http_transport(method: str, path: str, body: dict[str, Any] | None) -> dict[str, Any]:
    from .secrets import get_secret

    token = get_secret("todoist_token")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{API}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json",
        "X-Request-Id": str(uuid.uuid4())})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise TodoistError(scrub(f"Todoist HTTP {e.code} on {method} {path.split('?')[0]}: "
                                 f"{e.read()[:200].decode('utf-8', 'replace')}")) from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise TodoistError(f"Todoist unreachable: {e}") from None
    return json.loads(raw) if raw else {}


def edition_url(day: date) -> str:
    return f"{load_config()['site']['base_url'].rstrip('/')}/e/{day.isoformat()}/"


def payload(day: date, link: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    s = settings(cfg)
    due = due_utc(day, s["due_local"], next_day=True, cfg=cfg)
    return {"content": s["content"], "description": link, "labels": [s["label"]],
            "due_datetime": due.strftime("%Y-%m-%dT%H:%M:%SZ")}


def reminder_command(day: date, task_id: str, cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    s = settings(cfg)
    if not s["reminder_local"]:
        return None
    at = due_utc(day, s["reminder_local"], next_day=False, cfg=cfg)
    return {"type": "reminder_add", "uuid": str(uuid.uuid4()), "temp_id": str(uuid.uuid4()),
            "args": {"item_id": task_id, "type": "absolute", "due": {"date": at.strftime("%Y-%m-%dT%H:%M:%SZ")}}}


def masked(p: dict[str, Any]) -> dict[str, Any]:
    return {**p, "description": scrub(p["description"])}


def _state(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def find_existing(day: date, transport: Transport, label: str) -> str | None:
    """An open task with our label whose description links this edition."""
    url, cursor = edition_url(day), None
    for _ in range(10):
        q = f"/tasks?label={urllib.request.quote(label)}&limit=200" + (f"&cursor={cursor}" if cursor else "")
        r = transport("GET", q, None)
        for t in r.get("results", []):
            if url in (t.get("description") or ""):
                return str(t["id"])
        cursor = r.get("next_cursor")
        if not cursor:
            break
    return None


def ensure_task(day: date, *, transport: Transport | None = None, dry_run: bool = False,
                state_path: Path | None = None, link: str | None = None) -> dict[str, Any]:
    """Create the reading task for this edition unless it already exists. Returns a safe status dict."""
    s = settings()
    sp = state_path or STATE
    if link is None:
        link = edition_url(day)
        if s["link_with_token"]:
            from .cli import edition_link

            try:
                link = edition_link(day, with_token=True)
            except RuntimeError:
                pass  # no token configured: plain link (the site still asks for the token)
    body = payload(day, link)
    known = _state(sp).get(day.isoformat())
    if dry_run:
        return {"action": "dry-run", "known_task": bool(known), "payload": masked(body),
                "reminder": bool(s["reminder_local"])}
    if not s["enabled"]:
        return {"action": "disabled"}
    if known:
        return {"action": "exists", "task_id": known, "source": "state"}
    t = transport or _http_transport
    found = find_existing(day, t, s["label"])
    if found:
        _save(sp, day, found)
        return {"action": "exists", "task_id": found, "source": "todoist"}
    task = t("POST", "/tasks", body)
    tid = str(task["id"])
    _save(sp, day, tid)
    out: dict[str, Any] = {"action": "created", "task_id": tid, "reminder": None}
    cmd = reminder_command(day, tid)
    if cmd:
        try:
            r = t("POST", "/sync", {"commands": [cmd]})
            ok = (r.get("sync_status") or {}).get(cmd["uuid"]) == "ok"
            out["reminder"] = "set" if ok else "not set (needs Todoist Pro?)"
        except TodoistError as e:
            out["reminder"] = f"not set: {str(e)[:120]}"
    return out


def _save(path: Path, day: date, task_id: str) -> None:
    st = _state(path)
    st[day.isoformat()] = task_id
    _write_atomic(path, json.dumps(st, indent=2, sort_keys=True) + "\n")
