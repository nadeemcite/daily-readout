"""`readout daily`: the 21:00 job (P5).

  gate      the timer fires at 14:00, 15:30 and 17:00 UTC; the slot that is 21:00 local for that date runs
            (schedule.slot). The one at 22:30 local is a same-night catch-up: it runs only if that date's
            run did not complete (downtime), else it skips at once. Nothing happens unless armed.
  catch-up  commit + push any score summary the app wrote but could not commit (commit 3)
  generate  first model, one retry with the next model, then the lite fallback: an edition is never missed
  sunday    on Sundays: report card + mega-quiz + cached OpenAI cover
  render    HTML + assets + Read-Aloud audio, mark published
  commit 1  public/editions/<date>.json (metadata only)      commit 2  public/assets/<date>.json (+ cover)
  push      main -> origin as nadeemcite (pre-push hook verifies; never --no-verify)
  todoist   one "📰 Reading Task" per edition (idempotent)

Every step's outcome goes to data/status.json; failures go to data/alerts.jsonl for Bob. Re-running the
same date is safe: nothing is generated, committed or created twice.
"""

from __future__ import annotations

import fcntl
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from . import ROOT, alerts, generator, gitflow, schedule, todoist
from .render import STATIC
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


def _site_dir() -> Path:
    from .config import load_config

    return ROOT / load_config()["site"]["out_dir"]


def _load(st: Store, day: date) -> tuple[Edition, str | None] | None:
    row = st.one("SELECT content, content_model FROM editions WHERE edition_date = ?", (day.isoformat(),))
    if not row:
        return None
    c = row["content"]
    return Edition.model_validate(c if isinstance(c, dict) else as_json(c)), row.get("content_model")


def completed(day: date) -> bool:
    """Did a daily run for this edition date finish without failures? (data/status.json completed_runs)"""
    return day.isoformat() in (alerts.read_status().get("completed_runs") or {})


def catch_up_scores(g: gitflow.Git, summary_dir: Path) -> list[str]:
    """Commit 3 for any score summary not yet in public/scores (app thread failed, or was disarmed)."""
    done = []
    for d in gitflow.scores_pending(g, summary_dir):
        s = json.loads((summary_dir / f"{d.isoformat()}.json").read_text(encoding="utf-8"))
        if gitflow.commit_score(g, s):
            done.append(d.isoformat())
    return done


def run(*, now: datetime | None = None, day: date | None = None, dry_run: bool = False, push: bool = True,
        use_todoist: bool = True, store: Store | None = None, git: gitflow.Git | None = None,
        llm_transport: Any = None, todoist_transport: todoist.Transport | None = None,
        image_transport: Any = None, render: bool = True, summary_dir: Path | None = None) -> Report:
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
        return _plan(rep, day, now, is_armed, store, git)
    if not is_armed:
        rep.action = "disarmed"
        rep.notes.append("automation is disarmed: nothing generated, committed, pushed or created "
                         "(run `readout automation arm` after review)")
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
        _run(rep, day, now, push=push, use_todoist=use_todoist, store=store, git=git, llm_transport=llm_transport,
             todoist_transport=todoist_transport, image_transport=image_transport, render=render,
             summary_dir=summary_dir)
    except Exception as e:  # noqa: BLE001 - never die silently: alert Bob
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


def _run(rep: Report, day: date, now: datetime, *, push: bool, use_todoist: bool, store: Store | None,
         git: gitflow.Git | None, llm_transport: Any, todoist_transport: Any, image_transport: Any,
         render: bool, summary_dir: Path | None) -> None:
    from .scoring import SUMMARY_DIR

    st = store or Store.open()
    g = git or gitflow.Git.from_config()

    # catch-up commit 3
    try:
        done = catch_up_scores(g, summary_dir or SUMMARY_DIR)
        rep.step("scores_catch_up", f"committed {', '.join(done)}" if done else "nothing pending")
    except Exception as e:  # noqa: BLE001
        rep.step("scores_catch_up", str(e), failed=True)
        alerts.alert("commit3", f"score summary catch-up failed: {e}", day=day)

    # generate (retry + lite live in generator.generate)
    loaded = _load(st, day)
    if loaded:
        ed, model = loaded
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
        ed, model = res.edition, res.model
        rep.notes += res.attempts
        rep.step("generate", f"{ed.kind} No. {ed.masthead.edition_no} via {model or 'lite'}")
        if ed.kind == "lite":
            alerts.alert("generate", f"{day}: models failed, the lite edition went out", level="warning", day=day)

    # Sunday special
    if day.weekday() == 6 and ed.kind != "lite":
        try:
            from .sunday import make_special

            ed, notes = make_special(day, store=st, transport=llm_transport, image_transport=image_transport)
            rep.notes += notes
            rep.step("sunday", "special ready" + (" + cover" if ed.sunday and ed.sunday.cover_image else ""))
            if any(n.startswith("cover failed") for n in notes):
                alerts.alert("sunday", next(n for n in notes if n.startswith("cover failed")), level="warning", day=day)
        except Exception as e:  # noqa: BLE001
            rep.step("sunday", str(e), failed=True)
            alerts.alert("sunday", f"Sunday special failed (regular edition still published): {e}",
                         level="warning", day=day)

    # render + publish
    if render:
        try:
            from .render import render_all

            render_all(audio=True)
            generator.mark_published(st, day)
            rep.step("render", "site rendered, edition published")
        except Exception as e:  # noqa: BLE001
            rep.step("render", str(e), failed=True)
            alerts.alert("render", f"render failed: {e}", day=day)
    else:
        rep.step("render", "skipped")

    # commits 1 + 2
    from .sunday import cover_file

    for name, fn in (("commit1", lambda: gitflow.commit_content(g, ed, model)),
                     ("commit2", lambda: gitflow.commit_assets(g, ed, _site_dir(), STATIC, cover_file(ed)))):
        try:
            sha = fn()
            rep.step(name, sha[:9] if sha else "unchanged (already committed)")
        except Exception as e:  # noqa: BLE001
            rep.step(name, str(e), failed=True)
            alerts.alert("commit", f"{name} failed: {e}", day=day)

    if push:
        try:
            rep.step("push", g.push())
        except Exception as e:  # noqa: BLE001
            rep.step("push", str(e), failed=True)
            alerts.alert("push", f"push to {g.remote}/{g.branch} failed: {e}", day=day)
    else:
        rep.step("push", "skipped")

    if use_todoist:
        try:
            t = todoist.ensure_task(day, transport=todoist_transport)
            rep.step("todoist", f"{t['action']}" + (f", reminder {t['reminder']}" if t.get("reminder") else ""))
        except Exception as e:  # noqa: BLE001
            rep.step("todoist", str(e), failed=True)
            alerts.alert("todoist", f"Todoist task not created: {e}", day=day)
    else:
        rep.step("todoist", "skipped")


def _plan(rep: Report, day: date, now: datetime, is_armed: bool, store: Store | None,
          git: gitflow.Git | None) -> Report:
    """--dry-run: what would happen. Reads only; writes, commits, pushes and API calls nothing."""
    rep.action = "dry-run"
    rep.step("armed", "yes" if is_armed else "NO (a real run would stop here)")
    try:
        st = store or Store.open()
        loaded = _load(st, day)
    except Exception as e:  # noqa: BLE001
        loaded = None
        rep.step("db", f"unreachable: {e}", failed=True)
    if loaded:
        ed, model = loaded
        rep.step("generate", f"exists ({ed.kind}) - would skip")
        rep.notes.append("commit1 public/editions/" + f"{day}.json = "
                         + json.dumps(gitflow.public_meta(ed, model=model), ensure_ascii=False))
    else:
        rep.step("generate", "would generate (model, retry, then lite fallback)")
    if day.weekday() == 6:
        rep.step("sunday", "would build report card + mega-quiz + cover (cached if present)")
    g = git or gitflow.Git.from_config()
    try:
        br = g.current_branch()
        rep.step("git", f"repo on '{br}'" + ("" if br == g.branch else f" (NOT {g.branch}: commits would fail)")
                 + f", {g.unpushed()} unpushed")
    except Exception as e:  # noqa: BLE001
        rep.step("git", str(e), failed=True)
    t = todoist.ensure_task(day, dry_run=True)
    rep.notes.append("todoist payload = " + json.dumps(t["payload"], ensure_ascii=False))
    rep.step("todoist", "known task, would skip" if t["known_task"] else "would create (after an existence check)")
    rep.notes.append("next real runs (UTC): " + ", ".join(f"{x:%Y-%m-%d %H:%M}" for x in schedule.next_runs(now)))
    return rep


def commit3_async(summary: dict[str, Any]) -> None:
    """Called by the app after a submit: commit + push the numbers-only score summary in the background."""
    import threading

    if not alerts.armed():
        return

    def work() -> None:
        day = summary.get("date")
        try:
            g = gitflow.Git.from_config()
            if gitflow.commit_score(g, summary):
                g.push()
            alerts.update_status({"last_commit3": {"date": day, "at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"), "ok": True}})
        except Exception as e:  # noqa: BLE001
            alerts.alert("commit3", f"score summary commit/push failed: {e}", day=day)
            alerts.update_status({"last_commit3": {"date": day, "ok": False}})

    threading.Thread(target=work, name="commit3", daemon=True).start()
