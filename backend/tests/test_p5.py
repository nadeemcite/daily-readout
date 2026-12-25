"""P5: schedule + timezone switch, alerts/status, the daily job end to end. All data is synthetic;
nothing here talks to a model, GitHub or the real DB."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

import pytest

from readout import ROOT, alerts, cleanup, daily, schedule
from readout.categories import run as categories
from readout.store import Store


UTC = timezone.utc


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=UTC)


# ---------------------------------------------------------------- schedule: ready before the day starts in Japan
@pytest.mark.parametrize("now,want", [
    ("2026-12-25T13:00", date(2026, 12, 26)),   # 22:00 in Japan: tomorrow there
    ("2026-12-25T14:00", date(2026, 12, 26)),
    ("2026-12-25T17:00", date(2026, 12, 26)),   # 02:00 in Japan on the 26th: the same day
    ("2026-12-25T05:00", date(2026, 12, 25)),   # by hand in the middle of the day
    ("2026-12-31T13:00", date(2027, 1, 1)),
])
def test_day_for(now, want):
    assert schedule.day_for(at(now)) == want


def test_next_runs():
    assert [f"{t:%m-%d %H:%M}" for t in schedule.next_runs(at("2026-12-25T13:30"), n=4)] == [
        "12-25 14:00", "12-25 17:00", "12-26 13:00", "12-26 14:00"]


def test_timer_unit_matches_config():
    timer = (ROOT.parent / "deploy/systemd/readout-daily.timer").read_text()
    assert re.findall(r"OnCalendar=\*-\*-\* (\d\d:\d\d):00 UTC", timer) == schedule.settings()["fire_utc"]
    assert "Persistent=false" in timer
    svc = (ROOT.parent / "deploy/systemd/readout-daily.service").read_text()
    assert "-m readout daily" in svc and "Type=oneshot" in svc and "Persistent" not in svc


# ---------------------------------------------------------------- alerts + status
def test_alerts_scrub_list_ack_and_status():
    a = alerts.alert("push", "failed https://read.devnadeem.com/e/2026-12-18/?t=SECRETTOKEN Bearer abc.def "
                             "token=xyz123 postgres://u:p@h/db test-edition-token-not-real", day=date(2026, 12, 18))
    raw = alerts.ALERTS.read_text()
    for bad in ("SECRETTOKEN", "abc.def", "xyz123", "u:p@h", "test-edition-token-not-real"):
        assert bad not in raw
    assert a["for"] == "bob" and not a["ack"]
    alerts.alert("audio", "second", level="warning")
    assert len(alerts.read_alerts()) == 2
    s = alerts.update_status({"last_run": {"ok": False}})
    assert s["unacked_alerts"] == 2
    assert alerts.ack([a["id"]]) == 1 and len(alerts.read_alerts()) == 1
    assert alerts.ack(all_=True) == 1 and alerts.read_alerts() == []
    assert len(alerts.read_alerts(include_acked=True)) == 2
    assert oct(alerts.ALERTS.stat().st_mode & 0o777) == "0o600"


def test_arm_switch_defaults_off():
    assert alerts.armed() is False
    alerts.set_armed(True)
    assert alerts.armed() is True
    alerts.set_armed(False)
    assert alerts.armed() is False


# ---------------------------------------------------------------- daily job end to end


@pytest.fixture
def world(monkeypatch):
    """The nightly job with stand-ins for its two steps; the real ones have their own tests."""
    class World:
        st, calls, result, cleaned = Store.open(), [], {"ok": True, "result": "via m", "notes": []}, []

    monkeypatch.setattr(categories, "generate", lambda st, day, **k: World.calls.append(day) or {"story": World.result})
    monkeypatch.setattr(cleanup, "run", lambda st, day: World.cleaned.append(day) or "nothing old")
    return World


def test_daily_disarmed_does_nothing(world):
    assert daily.run(now=at("2026-12-18T14:00"), store=world.st).action == "disarmed"
    plan = daily.run(now=at("2026-12-18T14:00"), dry_run=True, store=world.st)
    assert plan.action == "dry-run" and plan.steps["story"] == "would generate"
    assert world.calls == [] and world.cleaned == [] and alerts.read_alerts() == []


def test_daily_full_run(world):
    alerts.set_armed(True)
    r = daily.run(now=at("2026-12-17T13:02"), store=world.st)
    assert r.ok and r.steps == {"story": "via m", "questions": "0 answered, 0 declined, 0 failed", "cleanup": "nothing old"} and world.calls == [date(2026, 12, 18)]
    s = alerts.read_status()
    assert s["last_run"]["ok"] is True and s["armed"] is True and s["unacked_alerts"] == 0


def test_cleanup_trouble_does_not_fail_the_night(world, monkeypatch):
    alerts.set_armed(True)
    monkeypatch.setattr(cleanup, "run", lambda st, day: 1 / 0)
    r = daily.run(day=date(2026, 12, 18), store=world.st)
    assert r.ok and "skipped" in r.steps["cleanup"]
    assert [(a["source"], a["level"]) for a in alerts.read_alerts()] == [("cleanup", "warning")]


def test_every_run_of_the_evening_works_on_the_same_day(world):
    alerts.set_armed(True)
    world.result = {"ok": False, "result": "MISSING", "notes": []}
    assert not daily.run(now=at("2026-12-20T13:00"), store=world.st).ok
    assert [a["source"] for a in alerts.read_alerts()] == ["story"]
    world.result = {"ok": True, "result": "via m", "notes": []}
    assert all(daily.run(now=at(f"2026-12-20T{t}"), store=world.st).ok for t in ("14:00", "17:00"))
    assert world.calls == [date(2026, 12, 21)] * 3
