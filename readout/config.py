"""Load config.yaml (non-secret settings only)."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from . import ROOT

CONFIG_PATH = ROOT / "config.yaml"


@lru_cache(maxsize=1)
def load_config(path: Path | None = None) -> dict[str, Any]:
    with open(path or CONFIG_PATH, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def local_tz(on: date, cfg: dict[str, Any] | None = None) -> ZoneInfo:
    """Nadeem's timezone on a given date (Asia/Bangkok until 2026-12-20, then Asia/Kolkata)."""
    cfg = cfg or load_config()
    for rule in cfg["timezone_schedule"]:
        until = rule.get("until")
        if until is None or on <= date.fromisoformat(str(until)):
            return ZoneInfo(rule["tz"])
    raise ValueError("timezone_schedule has no open-ended rule")
