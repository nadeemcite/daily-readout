"""`readout daily`: the 21:00 job.

  gate      the timer fires at 14:00, 15:30 and 17:00 UTC; the slot that is 21:00 local for that date runs
            (schedule.slot). The one at 22:30 local is a same-night catch-up: it runs only if that date's
            run did not complete (downtime), else it skips at once. Nothing happens unless armed.
  generate  up to three tries across the models, then the lite fallback: an edition is never missed
  publish   mark the edition published (the site reads it from the database)
  audio     Phonon story track + clips for this edition
  categories  the new content, one category at a time (readout/categories/); stage 3 of the replan shows it

Every step's outcome goes to data/status.json; failures go to data/alerts.jsonl. Re-running the same date
is safe: nothing is generated twice.
"""

from __future__ import annotations

import fcntl
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from . import alerts, generator, schedule
from .schema import Edition
from .store import Store, as_json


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


def _load(st: Store, day: date) -> tuple[Edition, str | None] | None:
    row = st.one("SELECT content, content_model FROM editions WHERE edition_date = ?", (day.isoformat(),))
    if not row:
        return None
    c = row["content"]
    return Edition.model_validate(c if isinstance(c, dict) else as_json(c)), row.get("content_model")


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
        try:
            _run(rep, day, audio=audio, st=st, llm_transport=llm_transport)
        finally:  # the old page and the new categories never stop each other
            _categories(rep, day, audio=audio, st=st, llm_transport=llm_transport)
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


def _run(rep: Report, day: date, *, audio: bool, st: Store, llm_transport: Any) -> None:
    # generate (retry + lite live in generator.generate)
    loaded = _load(st, day)
    if loaded:
        ed, _ = loaded
        rep.step("generate", f"exists ({ed.kind}, No. {ed.masthead.edition_no})")
    else:
        try:
            res = generator.generate(day, store=st, transport=llm_transport)
        except Exception as e:  # noqa: BLE001 - one more try forcing the lite edition
            rep.notes.append(f"generate failed ({str(e)[:200]}); trying the lite edition")
            try:
                res = generator.generate(day, store=st, lite=True, transport=llm_transport)
            except Exception as e2:  # noqa: BLE001
                rep.step("generate", f"{e2}", failed=True)
                alerts.alert("generate", f"no edition for {day}: {e2}", level="critical", day=day)
                return
        ed = res.edition
        rep.notes += res.attempts
        rep.step("generate", f"{ed.kind} No. {ed.masthead.edition_no} via {res.model or 'lite'}")
        if ed.kind == "lite":
            alerts.alert("generate", f"{day}: models failed, the lite edition went out", level="warning", day=day)

    generator.mark_published(st, day)
    rep.step("publish", "published")

    if not audio:
        rep.step("audio", "skipped")
        return
    try:
        from .render import build_audio

        rep.step("audio", build_audio(ed))
    except Exception as e:  # noqa: BLE001 - the page still works: it asks the audio server for clips
        rep.step("audio", str(e), failed=True)
        alerts.alert("audio", f"audio build failed: {e}", day=day)


def _categories(rep: Report, day: date, *, audio: bool, st: Store, llm_transport: Any) -> None:
    """The new per-category content. Nothing shows it yet (the home page that does is replan stage 3)."""
    from .categories import run as categories

    for key, r in categories.generate(st, day, transport=llm_transport, audio=audio).items():
        rep.step(key, r["result"], failed=not r["ok"])
        rep.notes += [f"{key}: {n}" for n in r["notes"]]
        if not r["ok"]:
            alerts.alert(key, f"{day} {key}: {r['result']}", day=day)
        elif r["result"].startswith("spare"):
            alerts.alert(key, f"{day}: the models failed for {key}, a spare went out", level="warning", day=day)


def _plan(rep: Report, day: date, now: datetime, is_armed: bool, store: Store | None) -> Report:
    """--dry-run: what would happen. Reads only."""
    rep.action = "dry-run"
    rep.step("armed", "yes" if is_armed else "NO (a real run would stop here)")
    try:
        loaded = _load(store or Store.open(), day)
    except Exception as e:  # noqa: BLE001
        rep.step("db", f"unreachable: {e}", failed=True)
        return rep
    if loaded:
        rep.step("generate", f"exists ({loaded[0].kind}) - would skip")
    else:
        rep.step("generate", "would generate (models, then lite fallback)")
    rep.notes.append("next real runs (UTC): " + ", ".join(f"{x:%Y-%m-%d %H:%M}" for x in schedule.next_runs(now)))
    return rep
