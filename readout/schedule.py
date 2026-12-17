"""When does the daily job run? 21:00 in Nadeem's local timezone *for that date*.

The server clock is UTC. A systemd user timer fires at every candidate UTC time (14:00 = 21:00 ICT,
15:30 = 21:00 IST); `edition_due(now)` accepts exactly one of them per day. Until 2026-12-20 the zone is
Asia/Bangkok, from 2026-12-21 Asia/Kolkata (config.timezone_schedule), so on 20 Dec only 14:00 UTC
runs and from 21 Dec only 15:30 UTC runs - no edit needed on the switch day.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from .config import load_config, local_tz


def settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    a = (cfg or load_config()).get("automation") or {}
    return {"run_at": a.get("run_at", "21:00"), "window_minutes": int(a.get("window_minutes", 45)),
            "fire_utc": list(a.get("fire_utc") or ["14:00", "15:30"])}


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def edition_due(now_utc: datetime, cfg: dict[str, Any] | None = None) -> date | None:
    """The edition date to generate at `now_utc`, or None if it is not run_at (+window) locally."""
    cfg = cfg or load_config()
    s = settings(cfg)
    run_at, window = _hm(s["run_at"]), timedelta(minutes=s["window_minutes"])
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    base = now_utc.astimezone(timezone.utc).date()
    for d in (base - timedelta(days=1), base, base + timedelta(days=1)):
        tz = local_tz(d, cfg)
        local = now_utc.astimezone(tz)
        if local.date() != d:
            continue
        start = datetime.combine(d, run_at, tzinfo=tz)
        if start <= local < start + window:
            return d
    return None


def local_fire_utc(d: date, cfg: dict[str, Any] | None = None) -> datetime:
    """The UTC instant of run_at on local date d."""
    cfg = cfg or load_config()
    return datetime.combine(d, _hm(settings(cfg)["run_at"]), tzinfo=local_tz(d, cfg)).astimezone(timezone.utc)


def next_runs(after_utc: datetime, n: int = 3, cfg: dict[str, Any] | None = None) -> list[datetime]:
    """Next n real runs (UTC): run_at local on each date, only if a timer slot covers it."""
    cfg = cfg or load_config()
    slots = {_hm(x) for x in settings(cfg)["fire_utc"]}
    out: list[datetime] = []
    d = after_utc.astimezone(timezone.utc).date() - timedelta(days=1)
    while len(out) < n and d < after_utc.date() + timedelta(days=30):
        t = local_fire_utc(d, cfg)
        if t > after_utc and t.time().replace(second=0, microsecond=0) in slots:
            out.append(t)
        d += timedelta(days=1)
    return out


def due_utc(day: date, hhmm: str, *, next_day: bool, cfg: dict[str, Any] | None = None) -> datetime:
    """A local wall-clock time on day (or the day after) as UTC, using the zone of that calendar date."""
    cfg = cfg or load_config()
    d = day + timedelta(days=1) if next_day else day
    return datetime.combine(d, _hm(hhmm), tzinfo=local_tz(d, cfg)).astimezone(timezone.utc)
