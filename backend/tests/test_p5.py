"""P5: schedule + timezone switch, Todoist payload/idempotency (fake API), 3-commit flow (local bare remote),
alerts/status, daily job end to end, Sunday special (fake LLM + fake image API). All data is synthetic;
nothing here talks to Todoist, OpenAI, GitHub or the real DB."""

from __future__ import annotations

import base64
import json
import re
import subprocess
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from readout import ROOT, alerts, daily, generator, gitflow, render, schedule, scoring, sunday, todoist, wordbank
from readout.schema import Edition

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
    assert "-m readout daily" in svc and "Type=oneshot" in svc and "no-verify" not in svc


# ---------------------------------------------------------------- Todoist
class FakeTodoist:
    def __init__(self, existing=None, reminder_ok=True):
        self.calls, self.tasks, self.reminder_ok = [], list(existing or []), reminder_ok

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/tasks"):
            return {"results": self.tasks, "next_cursor": None}
        if method == "POST" and path == "/tasks":
            t = {"id": str(1000 + len(self.tasks)), **body}
            self.tasks.append(t)
            return t
        if method == "POST" and path == "/sync":
            u = body["commands"][0]["uuid"]
            return {"sync_status": {u: "ok" if self.reminder_ok else {"error": "premium only"}}}
        raise AssertionError(path)


def test_todoist_payload_due_next_day_local():
    p = todoist.payload(date(2026, 12, 18), "https://x/e/2026-12-18/?t=abc")
    assert p["content"] == "📰 Reading Task" and p["labels"] == ["reading"]
    assert p["due_datetime"] == "2026-12-18T18:30:00Z"          # 01:30 ICT on the 19th
    assert todoist.payload(date(2026, 12, 20), "u")["due_datetime"] == "2026-12-20T20:00:00Z"  # 01:30 IST 21st
    assert todoist.payload(date(2026, 12, 21), "u")["due_datetime"] == "2026-12-21T20:00:00Z"
    cmd = todoist.reminder_command(date(2026, 12, 18), "42")
    assert cmd["args"]["due"]["date"] == "2026-12-18T15:30:00Z" and cmd["args"]["item_id"] == "42"  # 22:30 ICT
    assert "project_id" not in p  # no project: Todoist puts it in the Inbox


def test_todoist_idempotent_and_token_masked():
    day = date(2026, 12, 18)
    fake = FakeTodoist()
    dry = todoist.ensure_task(day, transport=fake, dry_run=True)
    assert fake.calls == [] and dry["payload"]["description"] == "https://read.devnadeem.com/e/2026-12-18/"
    assert "test-edition-token" not in json.dumps(dry)
    r1 = todoist.ensure_task(day, transport=fake)
    assert r1["action"] == "created" and r1["reminder"] == "set"
    posted = [c for c in fake.calls if c[:2] == ("POST", "/tasks")]
    assert len(posted) == 1 and posted[0][2]["description"] == "https://read.devnadeem.com/e/2026-12-18/"
    assert "?t=" not in json.dumps(posted) and "test-edition-token-not-real" not in json.dumps(fake.calls)
    r2 = todoist.ensure_task(day, transport=fake)
    assert r2 == {"action": "exists", "task_id": r1["task_id"], "source": "state"}
    todoist.STATE.unlink()  # state lost: the existing task is still found by its edition URL
    r3 = todoist.ensure_task(day, transport=fake)
    assert r3["action"] == "exists" and r3["source"] == "todoist"
    assert len([c for c in fake.calls if c[:2] == ("POST", "/tasks")]) == 1
    r4 = todoist.ensure_task(date(2026, 12, 19), transport=FakeTodoist(reminder_ok=False))
    assert r4["action"] == "created" and r4["reminder"].startswith("not set")


# ---------------------------------------------------------------- alerts + status
def test_alerts_scrub_list_ack_and_status():
    a = alerts.alert("push", "failed https://read.devnadeem.com/e/2026-12-18/?t=SECRETTOKEN Bearer abc.def "
                             "token=xyz123 postgres://u:p@h/db test-edition-token-not-real", day=date(2026, 12, 18))
    raw = alerts.ALERTS.read_text()
    for bad in ("SECRETTOKEN", "abc.def", "xyz123", "u:p@h", "test-edition-token-not-real"):
        assert bad not in raw
    assert a["for"] == "bob" and not a["ack"]
    alerts.alert("todoist", "second", level="warning")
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


# ---------------------------------------------------------------- git flow (local bare remote)
def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    _git(work, "config", "user.name", "Synthetic Test")  # temp repo only; the real repo keeps its own identity
    _git(work, "config", "user.email", "test@example.invalid")
    (work / "README.md").write_text("synthetic\n")
    _git(work, "add", "README.md")
    _git(work, "commit", "-q", "-m", "init")
    _git(work, "remote", "add", "origin", str(bare))
    _git(work, "push", "-q", "origin", "main")
    return gitflow.Git(work, "origin", "main", "public"), bare


def _edition(day="2026-12-18") -> Edition:
    d = json.loads((ROOT / "content/editions/2026-12-16.json").read_text())
    d["date"] = day
    return Edition.model_validate(d)


def test_public_files_have_no_personal_words(repo):
    g, _ = repo
    ed = _edition()
    meta = gitflow.public_meta(ed, model="m")
    text = json.dumps(meta)
    assert ed.word_wall.word.lower() not in text.lower() and ed.word_wall.meaning not in text
    english = [w.word for w in ed.puzzle.word_search if w.word.lower() not in ed.tech_word.term.lower()]
    assert english and all(w.lower() not in text.lower() for w in english)  # the tech term itself is public
    with pytest.raises(ValueError):
        gitflow.assert_public({"x": {"meaning": "secret"}})
    gitflow.assert_public({"words": {"correct": 1, "missed": 0}})  # SR counts are fine
    with pytest.raises(ValueError):
        gitflow.assert_public({"words": ["lumen"]})


def test_wish_derived_tech_term_is_not_published():
    d = json.loads((ROOT / "content/editions/2026-12-16.json").read_text())
    d["tech_word"]["term"] = "my private question about my bank loan"
    assert gitflow.public_meta(Edition.model_validate(d))["tech_term"] is None


def test_three_commit_flow_and_push(repo, tmp_path):
    g, bare = repo
    ed = _edition()
    (g.repo / "dirty.txt").write_text("unrelated work in progress\n")
    site = tmp_path / "site"
    (site / "e" / "2026-12-18").mkdir(parents=True)
    (site / "e" / "2026-12-18" / "index.html").write_text("<html>secret word</html>")
    c1 = gitflow.commit_content(g, ed, "m")
    c2 = gitflow.commit_assets(g, ed, site, render.STATIC)
    c3 = gitflow.commit_score(g, {"date": "2026-12-18", "score": 15.5, "max": 20, "pct": 78, "edition_no": 3,
                                  "badges": ["streak-3"], "words": {"correct": 2, "close": 0, "missed": 1},
                                  "answers": {"interview": "his raw answer"}})
    assert c1 and c2 and c3 and len({c1, c2, c3}) == 3
    assert gitflow.commit_content(g, ed, "m") is None  # unchanged -> no empty commit
    assert g.unpushed() == 3 and g.push() == "pushed" and g.unpushed() == 0
    log = _git(bare, "log", "--format=%s", "main").splitlines()
    assert log[0].startswith("Score 15.5/20") and "content log" in log[2] and "assets manifest" in log[1]
    files = _git(bare, "ls-tree", "-r", "--name-only", "main").splitlines()
    assert sorted(files) == ["README.md", "public/assets/2026-12-18.json", "public/editions/2026-12-18.json",
                             "public/scores/2026-12-18.json"]
    score = json.loads(_git(bare, "show", "main:public/scores/2026-12-18.json"))
    assert "answers" not in score and score["words"] == {"correct": 2, "close": 0, "missed": 1}
    man = _git(bare, "show", "main:public/assets/2026-12-18.json")
    assert "secret word" not in man and "index.html" in man
    assert "dirty.txt" in _git(g.repo, "status", "--porcelain")  # untouched


def test_commit_refuses_wrong_branch_and_push_failure_raises(repo):
    g, bare = repo
    _git(g.repo, "checkout", "-q", "-b", "feature")
    with pytest.raises(gitflow.GitError, match="not 'main'"):
        gitflow.commit_content(g, _edition(), None)
    _git(g.repo, "checkout", "-q", "main")
    bad = gitflow.Git(g.repo, "nowhere", "main")
    with pytest.raises(gitflow.GitError, match="push failed"):
        bad.push()


def test_scores_catch_up(repo, tmp_path):
    g, _ = repo
    sd = tmp_path / "summaries"
    sd.mkdir()
    (sd / "2026-12-18.json").write_text(json.dumps({"date": "2026-12-18", "score": 10, "max": 20, "pct": 50}))
    assert gitflow.scores_pending(g, sd) == [date(2026, 12, 18)]
    assert daily.catch_up_scores(g, sd) == ["2026-12-18"]
    assert gitflow.scores_pending(g, sd) == [] and daily.catch_up_scores(g, sd) == []


def test_commit3_hook_only_commits_when_armed(repo, tmp_path, monkeypatch):
    g, bare = repo
    monkeypatch.setattr(scoring, "SUMMARY_DIR", tmp_path / "sum")
    monkeypatch.setattr(gitflow.Git, "from_config", classmethod(lambda cls: g))
    started = []

    class Sync(threading.Thread):
        def start(self):
            started.append(1)
            self.run()

    monkeypatch.setattr(threading, "Thread", Sync)
    s = {"date": "2026-12-18", "score": 12, "max": 20, "pct": 60, "feedback": "raw"}
    scoring.commit3_hook(s)
    assert started == [] and g.unpushed() == 0  # disarmed: file only
    alerts.set_armed(True)
    scoring.commit3_hook(s)
    assert started == [1] and g.unpushed() == 0  # committed and pushed
    assert "public/scores/2026-12-18.json" in _git(bare, "ls-tree", "-r", "--name-only", "main")
    assert alerts.read_status()["last_commit3"]["ok"] is True


# ---------------------------------------------------------------- daily job end to end
@pytest.fixture
def world(st, repo, tmp_path, monkeypatch):  # noqa: F811
    wordbank.import_bank(st, BANK, LOG)
    g, bare = repo
    monkeypatch.setattr(scoring, "SUMMARY_DIR", tmp_path / "sum")
    monkeypatch.setattr(daily, "_site_dir", lambda: tmp_path / "site")
    monkeypatch.setattr(sunday, "COVER_DIR", tmp_path / "covers")
    return st, g, bare


def test_daily_disarmed_and_off_schedule_do_nothing(world):
    st, g, _ = world
    fake, td = Fake(), FakeTodoist()
    r = daily.run(now=at("2026-12-18T17:00"), store=st, git=g, llm_transport=fake, todoist_transport=td)
    assert r.action == "skip" and fake.calls == []
    r = daily.run(now=at("2026-12-18T14:00"), store=st, git=g, llm_transport=fake, todoist_transport=td)
    assert r.action == "disarmed" and fake.calls == [] and td.calls == [] and g.unpushed() == 0
    assert st.val("SELECT COUNT(*) FROM editions") == 0
    d = daily.run(now=at("2026-12-18T14:00"), dry_run=True, store=st, git=g, todoist_transport=td)
    assert d.action == "dry-run" and td.calls == [] and st.val("SELECT COUNT(*) FROM editions") == 0
    assert alerts.read_alerts() == []


def test_daily_full_run_is_idempotent(world):
    st, g, bare = world
    alerts.set_armed(True)
    fake, td = Fake(), FakeTodoist()
    r = daily.run(now=at("2026-12-18T14:02"), store=st, git=g, llm_transport=fake, todoist_transport=td,
                  render=False)
    assert r.ok, r.steps
    assert r.day == date(2026, 12, 18) and r.steps["push"] == "pushed" and r.steps["todoist"].startswith("created")
    assert re.fullmatch(r"[0-9a-f]{9}", r.steps["commit1"]) and re.fullmatch(r"[0-9a-f]{9}", r.steps["commit2"])
    subjects = _git(bare, "log", "--format=%s", "main").splitlines()
    assert len(subjects) == 3  # init + content + assets
    word = st.val("SELECT content FROM editions")
    w = json.loads(word)["word_wall"]["word"] if isinstance(word, str) else word["word_wall"]["word"]
    for f in ("public/editions/2026-12-18.json", "public/assets/2026-12-18.json"):
        assert w.lower() not in _git(bare, "show", f"main:{f}").lower()
    n_calls = len(fake.calls)
    r2 = daily.run(day=date(2026, 12, 18), store=st, git=g, llm_transport=fake, todoist_transport=td, render=False)
    assert r2.ok and len(fake.calls) == n_calls and r2.steps["generate"].startswith("exists")
    assert r2.steps["commit1"].startswith("unchanged") and r2.steps["todoist"] == "exists"
    assert len([c for c in td.calls if c[:2] == ("POST", "/tasks")]) == 1
    assert len(_git(bare, "log", "--format=%s", "main").splitlines()) == 3
    s = alerts.read_status()
    assert s["last_run"]["ok"] is True and s["armed"] is True and s["unacked_alerts"] == 0


def test_daily_lite_fallback_and_failures_alert(world):
    st, g, _ = world
    alerts.set_armed(True)
    r = daily.run(day=date(2026, 12, 18), store=st, git=g, llm_transport=Fake(bad=99),
                  todoist_transport=FakeTodoist(), render=False)
    assert "lite" in r.steps["generate"]
    assert [a["level"] for a in alerts.read_alerts()] == ["warning"]  # an edition still went out
    g.remote = "nowhere"
    r = daily.run(day=date(2026, 12, 19), store=st, git=g, llm_transport=Fake(), todoist_transport=FakeTodoist(),
                  render=False)
    assert not r.ok and r.steps["push"].startswith("FAILED")
    assert any(a["source"] == "push" for a in alerts.read_alerts())


def test_daily_generation_total_failure_is_critical(world, monkeypatch):
    st, g, _ = world
    alerts.set_armed(True)

    def boom(*a, **k):
        raise RuntimeError("db unreachable")

    monkeypatch.setattr(generator, "generate", boom)
    r = daily.run(day=date(2026, 12, 18), store=st, git=g, todoist_transport=FakeTodoist(), render=False)
    assert not r.ok and g.unpushed() == 0
    assert [(a["source"], a["level"]) for a in alerts.read_alerts()] == [("generate", "critical")]


# ---------------------------------------------------------------- Sunday special
class SundayFake(Fake):
    def __call__(self, body):
        user = body["messages"][1]["content"]
        if "weekly special" not in user:
            return super().__call__(body)
        self.calls.append(body)
        words = re.findall(r'^- "([^"]+)":', user, re.M)
        out = {"cover_title": "A Week of Words", "cover_blurb": "You did great.", "teacher_note": "Keep going!",
               "mega_quiz": [{"type": "mcq", "q": f"What does “{w}” mean?", "options": ["a", "b", "c", "d"],
                              "answer": 1, "why": "Because."} for w in words]}
        return {"message": {"content": json.dumps(out)}, "prompt_eval_count": 50, "eval_count": 50, "done_reason": "stop"}


def _png() -> str:
    return base64.b64encode(b"RIFF\x00\x00\x00\x00WEBPVP8 fake-image").decode()


def test_sunday_special_report_quiz_cover_cached(world, tmp_path):
    st, g, bare = world
    fake = SundayFake()
    sun = date(2026, 12, 20)
    assert sun.weekday() == 6
    for i in range(6):  # Mon 14 .. Sat 19
        generator.generate(sun - timedelta(days=6 - i), store=st, transport=fake)
    st.run("INSERT INTO streaks (day, completed, score, max_score, current_streak, best_streak, user_id) "
           "VALUES ('2026-12-15', 1, 17, 20, 1, 1, (SELECT id FROM users WHERE is_owner = 1))")
    st.commit()
    generator.generate(sun, store=st, transport=fake)
    images = []

    def img(body):
        images.append(body)
        assert body["model"] == "gpt-image-2" and body["quality"] == "low" and body["output_format"] == "webp"
        return {"data": [{"b64_json": _png()}], "usage": {"total_tokens": 10}}

    ed, notes = sunday.make_special(sun, store=st, transport=fake, image_transport=img)
    assert ed.kind == "sunday" and len(ed.sunday.report) == 6 and len(ed.sunday.mega_quiz) >= 3
    tue = next(x for x in ed.sunday.report if x.day == "Tue")
    assert (tue.score, tue.max, tue.done) == (17, 20, True)
    assert ed.sunday.cover_image and len(images) == 1 and any("generated" in n for n in notes)
    week_words = [x.word.lower() for x in ed.sunday.report]
    assert not any(w in images[0]["prompt"].lower() for w in week_words)  # cover prompt is public-safe
    st.run("UPDATE editions SET kind = 'regular', content = ? WHERE edition_date = ?",  # force a rebuild
           (json.dumps({**json.loads(ed.model_dump_json(exclude_none=True)), "kind": "regular", "sunday": None}),
            sun.isoformat()))
    st.commit()
    ed2, notes2 = sunday.make_special(sun, store=st, transport=fake, image_transport=img)
    assert len(images) == 1 and any("cached" in n for n in notes2)  # never paid twice
    out = render.render_edition(ed2, tmp_path / "site")
    assert (out.parent / "cover.webp").is_file() and 'src="cover.webp"' in out.read_text()
    c = gitflow.commit_assets(g, ed2, tmp_path / "site", render.STATIC, sunday.cover_file(ed2))
    assert c and "public/covers/2026-12-20.webp" in _git(g.repo, "ls-tree", "-r", "--name-only", "main")


def test_sunday_fallback_quiz_without_llm(world):
    st, g, _ = world
    fake = Fake()  # answers the Sunday prompt with junk -> template + deterministic quiz
    sun = date(2026, 12, 20)
    for i in range(2):
        generator.generate(sun - timedelta(days=2 - i), store=st, transport=fake)
    generator.generate(sun, store=st, transport=fake)
    ed, notes = sunday.make_special(sun, store=st, transport=fake, cover=False)
    assert ed.kind == "sunday" and any("fell back" in n for n in notes)
    for q in ed.sunday.mega_quiz:
        assert 3 <= len(q.options) <= 4 and q.options[q.answer] in q.why


def test_daily_on_sunday_builds_special_and_alerts_on_cover_failure(world):
    st, g, _ = world
    alerts.set_armed(True)

    def img(body):
        raise RuntimeError("OpenAI images HTTP 500")

    r = daily.run(now=at("2026-12-20T14:01"), store=st, git=g, llm_transport=SundayFake(),
                  image_transport=img, todoist_transport=FakeTodoist(), render=False)
    assert r.steps["sunday"] == "special ready" and r.ok
    assert [a["source"] for a in alerts.read_alerts()] == ["sunday"]


def test_sample_editions_untouched():
    for d in ("2026-12-16", "2026-12-20"):
        raw = (ROOT / f"content/editions/{d}.json").read_text()
        assert "cover_image" not in raw


# ---------------------------------------------------------------- same-night catch-up
def _posts(td):
    return len([c for c in td.calls if c[:2] == ("POST", "/tasks")])


@pytest.mark.parametrize("day,main_at,catch_at", [
    (date(2026, 12, 19), "2026-12-19T14:00", "2026-12-19T15:30"),   # ICT
    (date(2026, 12, 20), "2026-12-20T14:00", "2026-12-20T15:30"),   # ICT, last day
    (date(2026, 12, 21), "2026-12-21T15:30", "2026-12-21T17:00"),   # IST, first day
])
def test_catchup_skips_when_main_run_completed(world, day, main_at, catch_at):
    st, g, bare = world
    alerts.set_armed(True)
    fake, td = Fake(), FakeTodoist()
    r = daily.run(now=at(main_at), store=st, git=g, llm_transport=fake, todoist_transport=td, render=False)
    assert r.ok and r.action == "run" and r.day == day, r.steps
    assert day.isoformat() in alerts.read_status()["completed_runs"]
    n_calls, n_log = len(fake.calls), len(_git(bare, "log", "--format=%s", "main").splitlines())
    c = daily.run(now=at(catch_at), store=st, git=g, llm_transport=fake, todoist_transport=td, render=False)
    assert c.action == "skip" and c.day == day and c.steps == {} and "already completed" in c.notes[0]
    assert len(fake.calls) == n_calls and _posts(td) == 1
    assert len(_git(bare, "log", "--format=%s", "main").splitlines()) == n_log == 3


@pytest.mark.parametrize("day,catch_at", [
    (date(2026, 12, 19), "2026-12-19T15:30"),
    (date(2026, 12, 20), "2026-12-20T15:30"),
    (date(2026, 12, 21), "2026-12-21T17:00"),
])
def test_catchup_runs_once_when_main_was_missed(world, day, catch_at):
    st, g, bare = world
    alerts.set_armed(True)
    fake, td = Fake(), FakeTodoist()
    c = daily.run(now=at(catch_at), store=st, git=g, llm_transport=fake, todoist_transport=td, render=False)
    assert c.ok and c.action == "catch-up" and c.day == day, c.steps
    assert c.steps["push"] == "pushed" and c.steps["todoist"].startswith("created")
    assert day.isoformat() in alerts.read_status()["completed_runs"]
    # a second firing in the same window (or a manual rerun) changes nothing
    c2 = daily.run(now=at(catch_at), store=st, git=g, llm_transport=fake, todoist_transport=td, render=False)
    assert c2.action == "skip"
    r3 = daily.run(day=day, store=st, git=g, llm_transport=fake, todoist_transport=td, render=False)
    assert r3.steps["commit1"].startswith("unchanged") and r3.steps["todoist"] == "exists"
    assert _posts(td) == 1 and len(_git(bare, "log", "--format=%s", "main").splitlines()) == 3


def test_catchup_retries_after_a_failed_main_run(world):
    st, g, bare = world
    alerts.set_armed(True)
    g.remote = "nowhere"
    td = FakeTodoist()
    r = daily.run(now=at("2026-12-21T15:30"), store=st, git=g, llm_transport=Fake(), todoist_transport=td,
                  render=False)
    assert not r.ok and "2026-12-21" not in (alerts.read_status().get("completed_runs") or {})
    g.remote = "origin"
    c = daily.run(now=at("2026-12-21T17:00"), store=st, git=g, llm_transport=Fake(), todoist_transport=td,
                  render=False)
    assert c.ok and c.action == "catch-up" and c.steps["push"] == "pushed", c.steps
    assert c.steps["commit1"].startswith("unchanged") and _posts(td) == 1
    assert len(_git(bare, "log", "--format=%s", "main").splitlines()) == 3


def test_catchup_disarmed_does_nothing(world):
    st, g, _ = world
    fake, td = Fake(), FakeTodoist()
    r = daily.run(now=at("2026-12-21T17:00"), store=st, git=g, llm_transport=fake, todoist_transport=td)
    assert r.action == "disarmed" and fake.calls == [] and td.calls == [] and g.unpushed() == 0
