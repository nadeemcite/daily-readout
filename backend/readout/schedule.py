"""Which day does a run make? Content for a day is ready before that day starts in Japan (00:00 there = 15:00 UTC the day before).

A systemd user timer fires at `fire_utc`: the main run, a second try before 15:00 UTC, and a last one that picks up what readers
changed in the evening (a new category, language or question). Every run is safe to repeat: what exists is kept.
Readers see a day when it starts in their own timezone (reader.local_day)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .config import load_config


def settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    a = (cfg or load_config())["automation"]
    return {"day_zone": a["day_zone"], "lead_hours": int(a["lead_hours"]), "fire_utc": list(a["fire_utc"])}


def day_for(now_utc: datetime, cfg: dict[str, Any] | None = None) -> date:
    """The current day in `day_zone`, or the next one when it starts within `lead_hours`."""
    s = settings(cfg)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    return (now_utc.astimezone(ZoneInfo(s["day_zone"])) + timedelta(hours=s["lead_hours"])).date()


def next_runs(after_utc: datetime, n: int = 3, cfg: dict[str, Any] | None = None) -> list[datetime]:
    base, times = after_utc.astimezone(timezone.utc).date(), [time.fromisoformat(x) for x in settings(cfg)["fire_utc"]]
    runs = sorted(datetime.combine(base + timedelta(days=d), t, tzinfo=timezone.utc) for d in range(n + 1) for t in times)
    return [t for t in runs if t > after_utc][:n]
