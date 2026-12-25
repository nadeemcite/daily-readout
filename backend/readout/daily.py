"""`readout daily`: the 21:00 job.

  gate      the timer fires at 14:00, 15:30 and 17:00 UTC; the slot that is 21:00 local for that date runs
            (schedule.slot). The one at 22:30 local is a same-night catch-up: it runs only if that date's
            run did not complete (downtime), else it skips at once. Nothing happens unless armed.
  content   one category at a time: English content, help per language in use, Phonon audio (categories/run.py)
  questions one waiting question per reader (inbox.py)
  cleanup   delete what is older than 14 days (cleanup.py)

Every step's outcome goes to data/status.json; failures go to data/alerts.jsonl. Re-running the same date
is safe: nothing is generated twice.
"""

from __future__ import annotations

import fcntl
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from . import alerts, schedule
from .store import Store


@dataclass
class Report:
    day: date | None
    action: str = "run"
    steps: dict[str, str] = field(default_factory=dict)
    ok: bool = True
    notes: list[str] = field(default_factory=list)

    def step(self, name: str, result: str, *, failed: bool = False) -> None:
        self.steps[name] = ("FAILED: " if failed else "") + alerts.scrub(result)
        if failed:
            self.ok = False

    def as_dict(self) -> dict[str, Any]:
        return {"date": self.day.isoformat() if self.day else None, "action": self.action, "ok": self.ok,
                "steps": self.steps, "notes": self.notes}


def completed(day: date) -> bool:
    """Did a daily run for this edition date finish without failures? (data/status.json completed_runs)"""
    return day.isoformat() in (alerts.read_status().get("completed_runs") or {})


def run(*, now: datetime | None = None, day: date | None = None, dry_run: bool = False, audio: bool = True,
        store: Store | None = None, llm_transport: Any = None) -> Report:
    now = now or datetime.now(timezone.utc)
    mode = "manual"
    if day is None:
        sl = schedule.slot(now)
        if sl is None:
            r = Report(None, action="skip")
            r.notes.append(f"not run_at or catch-up local time at {now:%Y-%m-%d %H:%M} UTC")
            return r
        day, mode = sl
        if mode == "catchup" and completed(day):
            r = Report(day, action="skip")
            r.notes.append(f"catch-up: the {day} run already completed")
            return r
    assert day is not None
    rep = Report(day, action="catch-up" if mode == "catchup" else "run")
    is_armed = alerts.armed()
    if dry_run:
        return _plan(rep, day, now, is_armed, store)
    if not is_armed:
        rep.action = "disarmed"
        rep.notes.append("automation is disarmed: nothing generated (run `readout automation arm` after review)")
        alerts.update_status({"last_check": {"at": now.isoformat(timespec="seconds"), "date": day.isoformat(),
                                             "result": "disarmed"}, "armed": False})
        return rep

    alerts.LOCK.parent.mkdir(parents=True, exist_ok=True)
    lockf = open(alerts.LOCK.with_name("daily.lock"), "a+")
    try:
        fcntl.flock(lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        rep.action = "busy"
        rep.notes.append("another daily run holds the lock")
        return rep
    try:
        st = store or Store.open()
        _content(rep, day, audio=audio, st=st, llm_transport=llm_transport)
        _questions(rep, day, st, llm_transport)
        _cleanup(rep, day, st)
    except Exception as e:  # noqa: BLE001 - never die silently
        rep.step("crash", f"{type(e).__name__}: {e}", failed=True)
        alerts.alert("daily", f"daily job crashed: {type(e).__name__}: {e}", day=day)
    finally:
        fcntl.flock(lockf, fcntl.LOCK_UN)
        lockf.close()
        patch: dict[str, Any] = {}
        if rep.ok and rep.action in ("run", "catch-up"):
            patch["completed_runs"] = {day.isoformat(): datetime.now(timezone.utc).isoformat(timespec="seconds")}
        alerts.update_status({**patch, "armed": True, "last_run": {"at": now.isoformat(timespec="seconds"),
                                                          "finished": datetime.now(timezone.utc).isoformat(
                                                              timespec="seconds"), **rep.as_dict()},
                              "next_runs_utc": [t.isoformat() for t in schedule.next_runs(now)]})
    return rep


def _content(rep: Report, day: date, *, audio: bool, st: Store, llm_transport: Any) -> None:
    from .categories import run as categories

    for key, r in categories.generate(st, day, transport=llm_transport, audio=audio).items():
        rep.step(key, r["result"], failed=not r["ok"])
        rep.notes += [f"{key}: {n}" for n in r["notes"]]
        if not r["ok"]:
            alerts.alert(key, f"{day} {key}: {r['result']}", day=day)
        elif r["result"].startswith("spare"):
            alerts.alert(key, f"{day}: the models failed for {key}, a spare went out", level="warning", day=day)


def _questions(rep: Report, day: date, st: Store, llm_transport: Any) -> None:
    from . import inbox

    try:
        r = inbox.answer_all(st, day, transport=llm_transport)
    except Exception as e:  # noqa: BLE001 - the questions wait for tomorrow
        st.rollback()
        r = {"asked": 0, "answered": 0, "declined": 0, "failed": 1, "notes": [f"{type(e).__name__}: {str(e)[:160]}"]}
    rep.step("questions", f"{r['answered']} answered, {r['declined']} declined, {r['failed']} failed")
    rep.notes += r["notes"]
    if r["failed"]:
        alerts.alert("questions", f"{day}: {r['failed']} readers' questions not answered", level="warning", day=day)


def _cleanup(rep: Report, day: date, st: Store) -> None:
    from . import cleanup

    try:
        rep.step("cleanup", cleanup.run(st, day))
    except Exception as e:  # noqa: BLE001 - old content staying one more day must not fail the night
        st.rollback()
        rep.step("cleanup", f"skipped: {e}")
        alerts.alert("cleanup", f"14-day cleanup failed: {e}", level="warning", day=day)


def _plan(rep: Report, day: date, now: datetime, is_armed: bool, store: Store | None) -> Report:
    """--dry-run: what would happen. Reads only."""
    rep.action = "dry-run"
    rep.step("armed", "yes" if is_armed else "NO (a real run would stop here)")
    try:
        st = store or Store.open(migrate=False)
        have = {r["category"] for r in st.all("SELECT category FROM daily_content WHERE day = ?", (day.isoformat(),))}
    except Exception as e:  # noqa: BLE001
        rep.step("db", f"unreachable: {e}", failed=True)
        return rep
    from .categories import CATEGORIES, run as categories

    for key in CATEGORIES:
        rep.step(key, "exists" if key in have else "would generate" if categories.users_of(st, key) else "nobody has it on")
    rep.notes.append("next real runs (UTC): " + ", ".join(f"{x:%Y-%m-%d %H:%M}" for x in schedule.next_runs(now)))
    return rep
