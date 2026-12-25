"""P5: schedule + timezone switch, alerts/status, the daily job end to end. All data is synthetic;
nothing here talks to a model, GitHub or the real DB."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

import pytest

from readout import ROOT, alerts, daily, generator, render, schedule, wordbank

from test_p2 import BANK, LOG, Fake, st  # noqa: F401  (st is a fixture)

UTC = timezone.utc


def at(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=UTC)


# ---------------------------------------------------------------- schedule / timezone switch
@pytest.mark.parametrize("now,want", [
    ("2026-12-17T14:00", date(2026, 12, 17)),   # 21:00 ICT
    ("2026-12-17T14:44", date(2026, 12, 17)),   # inside the 45-minute window
    ("2026-12-17T14:45", None),
    ("2026-12-17T13:59", None),
    ("2026-12-17T15:30", None),                 # 22:30 ICT is catch-up, not a main run
    ("2026-12-20T14:00", date(2026, 12, 20)),   # last ICT day: 14:00 UTC runs
    ("2026-12-20T15:30", None),                 # ... 15:30 UTC is only its catch-up
    ("2026-12-21T14:00", None),                 # first IST day: 19:30 IST, no
    ("2026-12-21T15:30", date(2026, 12, 21)),   # 21:00 IST
    ("2027-03-01T15:30", date(2027, 3, 1)),
])
def test_edition_due_switches_on_21_dec(now, want):
    assert schedule.edition_due(at(now)) == want


def test_next_runs_cross_the_switch():
    runs = schedule.next_runs(at("2026-12-19T12:00"), n=4)
    assert [f"{t:%m-%d %H:%M}" for t in runs] == ["12-19 14:00", "12-20 14:00", "12-21 15:30", "12-22 15:30"]


def test_every_timer_slot_fires_exactly_once_per_day():
    for d in (date(2026, 12, 18), date(2026, 12, 20), date(2026, 12, 21), date(2027, 1, 5)):
        slots = [schedule.slot(at(f"{d}T{hm}")) for hm in schedule.settings()["fire_utc"]]
        assert [s for s in slots if s] and all(s is None or s[0] == d for s in slots), (d, slots)
        assert [s[1] for s in slots if s] == ["main", "catchup"], (d, slots)


@pytest.mark.parametrize("now,want", [
    ("2026-12-19T14:00", (date(2026, 12, 19), "main")),      # 21:00 ICT
    ("2026-12-19T15:30", (date(2026, 12, 19), "catchup")),   # 22:30 ICT
    ("2026-12-19T16:14", (date(2026, 12, 19), "catchup")),   # 23:14 ICT, last minute of the window
    ("2026-12-19T16:15", None),
    ("2026-12-19T17:00", None),                              # 00:00 ICT on the 20th: nothing
    ("2026-12-20T14:00", (date(2026, 12, 20), "main")),
    ("2026-12-20T15:30", (date(2026, 12, 20), "catchup")),
    ("2026-12-20T17:00", None),
    ("2026-12-21T14:00", None),                              # 19:30 IST: nothing
    ("2026-12-21T15:30", (date(2026, 12, 21), "main")),      # 21:00 IST
    ("2026-12-21T17:00", (date(2026, 12, 21), "catchup")),   # 22:30 IST
    ("2026-12-21T17:44", (date(2026, 12, 21), "catchup")),   # 23:14 IST
    ("2026-12-21T17:45", None),
])
def test_slot_main_and_catchup_across_the_switch(now, want):
    assert schedule.slot(at(now)) == want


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
def world(st, monkeypatch):  # noqa: F811
    from readout.categories import run as categories

    monkeypatch.setattr(categories, "generate", lambda *a, **k: {})  # has its own tests: test_categories.py
    wordbank.import_bank(st, BANK, LOG)
    return st


def _editions(st):  # noqa: F811
    return st.val("SELECT COUNT(*) FROM editions")


def test_daily_disarmed_and_off_schedule_do_nothing(world):
    fake = Fake()
    r = daily.run(now=at("2026-12-18T17:00"), store=world, llm_transport=fake)
    assert r.action == "skip"
    for t in ("2026-12-18T14:00", "2026-12-21T17:00"):  # main slot, catch-up slot
        assert daily.run(now=at(t), store=world, llm_transport=fake).action == "disarmed"
    assert daily.run(now=at("2026-12-18T14:00"), dry_run=True, store=world).action == "dry-run"
    assert fake.calls == [] and _editions(world) == 0 and alerts.read_alerts() == []


def test_daily_full_run_is_idempotent(world, monkeypatch):
    voiced = []
    monkeypatch.setattr(render, "build_audio", lambda ed: voiced.append(ed.date) or "3 clips")
    alerts.set_armed(True)
    fake, day = Fake(), date(2026, 12, 18)
    r = daily.run(now=at("2026-12-18T14:02"), store=world, llm_transport=fake)
    assert r.ok and r.day == day and set(r.steps) == {"generate", "publish", "audio"}, r.steps
    assert world.val("SELECT status FROM editions") == "published"
    n_calls = len(fake.calls)
    r2 = daily.run(day=day, store=world, llm_transport=fake)
    assert r2.ok and len(fake.calls) == n_calls and r2.steps["generate"].startswith("exists")
    assert _editions(world) == 1 and voiced == [day, day]  # only this edition's audio, never all of them
    s = alerts.read_status()
    assert s["last_run"]["ok"] is True and s["armed"] is True and s["unacked_alerts"] == 0


def test_daily_lite_fallback_alerts(world):
    alerts.set_armed(True)
    r = daily.run(day=date(2026, 12, 18), store=world, llm_transport=Fake(bad=99), audio=False)
    assert r.ok and "lite" in r.steps["generate"]
    assert [a["level"] for a in alerts.read_alerts()] == ["warning"]  # an edition still went out


def test_daily_generation_total_failure_is_critical(world, monkeypatch):
    alerts.set_armed(True)

    def boom(*a, **k):
        raise RuntimeError("db unreachable")

    monkeypatch.setattr(generator, "generate", boom)
    r = daily.run(day=date(2026, 12, 18), store=world, audio=False)
    assert not r.ok
    assert [(a["source"], a["level"]) for a in alerts.read_alerts()] == [("generate", "critical")]


# ---------------------------------------------------------------- same-night catch-up
SWITCH = [
    (date(2026, 12, 19), "2026-12-19T14:00", "2026-12-19T15:30"),   # ICT
    (date(2026, 12, 20), "2026-12-20T14:00", "2026-12-20T15:30"),   # ICT, last day
    (date(2026, 12, 21), "2026-12-21T15:30", "2026-12-21T17:00"),   # IST, first day
]


@pytest.mark.parametrize("day,main_at,catch_at", SWITCH)
def test_catchup_skips_when_main_run_completed(world, day, main_at, catch_at):
    alerts.set_armed(True)
    fake = Fake()
    r = daily.run(now=at(main_at), store=world, llm_transport=fake, audio=False)
    assert r.ok and r.action == "run" and r.day == day, r.steps
    assert day.isoformat() in alerts.read_status()["completed_runs"]
    n_calls = len(fake.calls)
    c = daily.run(now=at(catch_at), store=world, llm_transport=fake, audio=False)
    assert c.action == "skip" and c.day == day and c.steps == {} and "already completed" in c.notes[0]
    assert len(fake.calls) == n_calls


@pytest.mark.parametrize("day,main_at,catch_at", SWITCH)
def test_catchup_runs_once_when_main_was_missed(world, day, main_at, catch_at):
    alerts.set_armed(True)
    fake = Fake()
    c = daily.run(now=at(catch_at), store=world, llm_transport=fake, audio=False)
    assert c.ok and c.action == "catch-up" and c.day == day, c.steps
    assert day.isoformat() in alerts.read_status()["completed_runs"]
    assert daily.run(now=at(catch_at), store=world, llm_transport=fake, audio=False).action == "skip"
    assert _editions(world) == 1


def test_catchup_retries_after_a_failed_main_run(world, monkeypatch):
    alerts.set_armed(True)

    def broken(ed):
        raise RuntimeError("no voice")

    monkeypatch.setattr(render, "build_audio", broken)
    r = daily.run(now=at("2026-12-21T15:30"), store=world, llm_transport=Fake())
    assert not r.ok and "2026-12-21" not in (alerts.read_status().get("completed_runs") or {})
    assert world.val("SELECT status FROM editions") == "published"  # the edition is out, only its audio is missing
    assert [a["source"] for a in alerts.read_alerts()] == ["audio"]
    monkeypatch.setattr(render, "build_audio", lambda ed: "3 clips")
    c = daily.run(now=at("2026-12-21T17:00"), store=world, llm_transport=Fake())
    assert c.ok and c.action == "catch-up" and c.steps["audio"] == "3 clips", c.steps
