"""Command line: readout {migrate,dbcheck,secrets,render,tts,serve,generate,wordbank-import,papers-sync,edition-token,link,glossary,usage,...}."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="readout")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="apply DB migrations")
    sub.add_parser("dbcheck", help="test the DB connection (prints no credentials)")
    s = sub.add_parser("secrets", help="show where each secret resolves from (never values)")
    s.add_argument("--gsm", action="store_true", help="also probe Google Secret Manager")
    r = sub.add_parser("render", help="render edition JSON to static HTML")
    r.add_argument("content", nargs="*", help="edition JSON files (default: content/editions/*.json)")
    r.add_argument("--no-audio", action="store_true", help="skip building Phonon Read-Aloud audio")
    t = sub.add_parser("tts", help="(re)build Phonon audio: Read-Aloud track + Word Wall clips")
    t.add_argument("content", nargs="*", help="edition JSON files (default: all)")
    t.add_argument("--force", action="store_true", help="rebuild even if the script did not change")
    v = sub.add_parser("serve", help="run the FastAPI app")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=None)
    g = sub.add_parser("generate", help="generate (and render) the edition for a date")
    g.add_argument("--date", help="YYYY-MM-DD (default: today in the configured timezone)")
    g.add_argument("--force", action="store_true", help="regenerate an existing edition (refused if answered)")
    g.add_argument("--lite", action="store_true", help="skip the model: deterministic lite edition")
    g.add_argument("--no-render", action="store_true", help="only write DB + content JSON")
    g.add_argument("--no-audio", action="store_true", help="render without building Phonon audio")
    sub.add_parser("wordbank-import", help="one-time, idempotent import of the Lafzi word bank + review log (read-only gh)")
    sub.add_parser("papers-sync", help="refresh content/papers.json from nadeemcite/research-papers")
    sub.add_parser("edition-token", help="create the readout_edition_token secret in Secret Manager if missing")
    lk = sub.add_parser("link", help="print the clean edition link for a date (the site uses Google sign-in)")
    lk.add_argument("--date", help="YYYY-MM-DD (default: today)")
    an = sub.add_parser("animate", help="P4: add animation fields to an existing edition (one model call), then render")
    an.add_argument("--date", help="YYYY-MM-DD (default: today)")
    an.add_argument("--no-render", action="store_true")
    gl = sub.add_parser("glossary", help="add tap-a-word meanings to existing editions (one model call each), "
                                         "build the word clips, then render")
    gl.add_argument("--date", action="append", help="YYYY-MM-DD (repeatable; default: every edition without one)")
    gl.add_argument("--force", action="store_true", help="rewrite a glossary that already exists")
    gl.add_argument("--no-render", action="store_true")
    u = sub.add_parser("usage", help="LLM tokens + cost for a date")
    u.add_argument("--date")
    # ---- P5 automation
    dl = sub.add_parser("daily", help="P5: the 21:00 job (gate, generate, render, commits 1+2, push, Todoist)")
    dl.add_argument("--dry-run", action="store_true", help="show what would happen; write/commit/push/create nothing")
    dl.add_argument("--date", help="run for this edition date (skips the 21:00 gate, not the arm switch)")
    dl.add_argument("--now", help="pretend it is this UTC time (ISO), for checking the gate")
    dl.add_argument("--no-push", action="store_true")
    dl.add_argument("--no-todoist", action="store_true")
    am = sub.add_parser("automation", help="P5: status | arm | disarm (the timer no-ops while disarmed)")
    am.add_argument("action", choices=["status", "arm", "disarm"])
    al = sub.add_parser("alerts", help="P5: list unacknowledged alerts for Bob (or --all); acknowledge them")
    al.add_argument("--all", action="store_true")
    al.add_argument("--ack", nargs="+", metavar="ID")
    al.add_argument("--ack-all", action="store_true")
    al.add_argument("--json", action="store_true")
    td = sub.add_parser("todoist", help="P5: create the edition's Reading Task (idempotent); --dry-run shows the payload")
    td.add_argument("--date")
    td.add_argument("--dry-run", action="store_true")
    sc = sub.add_parser("scores-sync", help="P5: commit 3 catch-up - commit pending score summaries (and push)")
    sc.add_argument("--no-push", action="store_true")
    sn = sub.add_parser("sunday", help="P5: turn a Sunday's edition into the Sunday special (+ cached cover), render")
    sn.add_argument("--date")
    sn.add_argument("--no-cover", action="store_true")
    sn.add_argument("--no-render", action="store_true")
    a = p.parse_args(argv)

    if a.cmd == "migrate":
        from .db import connect, database_url, dialect_of, migrate

        url = database_url()
        d = dialect_of(url)
        conn = connect(url)
        applied = migrate(conn, d)
        print(f"[{d}] applied: {', '.join(applied) or 'nothing (up to date)'}")
    elif a.cmd == "dbcheck":
        from .db import check

        ok, msg = check()
        print(f"db: {'OK' if ok else 'FAILED'} - {msg}")
        return 0 if ok else 1
    elif a.cmd == "secrets":
        from .secrets import gcp_project, status

        print(f"gcp project: {'set' if gcp_project() else 'not set'}")
        for k, src in status(use_gsm=a.gsm).items():
            print(f"  {k:16} {src}")
    elif a.cmd == "render":
        from .render import render_all

        for out in render_all(a.content or None, audio=not a.no_audio):
            print(out)
    elif a.cmd == "tts":
        import time
        from pathlib import Path

        from . import tts
        from .render import CONTENT_DIR, load_edition

        if not tts.available():
            print("tts: ptts or ffmpeg is not installed (uv sync --extra tts)")
            return 1
        for f in [Path(c) for c in a.content] or sorted(CONTENT_DIR.glob("*.json")):
            ed = load_edition(f)
            t0 = time.time()
            clips = tts.build_clips(ed, force=a.force)
            story = ""
            if ed.read_aloud is not None:
                m = tts.build_read_audio(ed, force=a.force)
                story = f"{m['file']} {m['duration']:.0f}s audio + "
            print(f"{ed.date}: {story}{len(clips)} clips, voice {tts.settings()['voice']}, {time.time() - t0:.0f}s")
    elif a.cmd == "generate":
        return _generate(a)
    elif a.cmd == "wordbank-import":
        from . import wordbank
        from .store import Store

        bank, log = wordbank.fetch_from_github()
        st = Store.open()
        stats = wordbank.import_bank(st, bank, log)
        print(f"wordbank: {stats['words']} words in bank, {stats['inserted']} inserted, "
              f"{stats['existing']} already present, {stats['reviews']} review events")
    elif a.cmd == "papers-sync":
        from . import papers

        print(f"papers: {len(papers.sync())} papers -> {papers.PAPERS_FILE.name}")
    elif a.cmd == "edition-token":
        return _edition_token()
    elif a.cmd == "link":
        return _link(a)
    elif a.cmd == "animate":
        from .animate import animate
        from .render import render_all

        day = _day(a.date)
        ed, u = animate(day)
        t = ed.tech_word
        print(f"animate {day}: art {ed.word_wall.illustration}, tech {t.animation if t else '-'}"
              f"{' ' + str(len(t.tokens)) + ' labels' if t and t.tokens else ''}, "
              f"comic {[p.action for p in ed.comic.panels] if ed.comic else '-'}")
        print(f"  llm today: {u['calls']} calls, ${u['cost_usd']:.4f}")
        if not a.no_render:
            render_all()
    elif a.cmd == "glossary":
        from datetime import date as _date

        from . import glossary
        from .render import CONTENT_DIR, render_all

        days = [_day(d) for d in a.date] if a.date else [_date.fromisoformat(f.stem) for f in sorted(CONTENT_DIR.glob("*.json"))]
        for day in days:
            try:
                ed, n = glossary.backfill(day, force=a.force)
            except Exception as e:  # noqa: BLE001 - report and go on to the next edition
                print(f"glossary {day}: failed ({str(e)[:200]})")
                continue
            print(f"glossary {day}: {n} words" if ed.read_aloud else f"glossary {day}: no Read-Aloud story")
        if not a.no_render:
            render_all(audio=True)  # builds the new word clips too
    elif a.cmd == "usage":
        from . import llm
        from .store import Store

        day = _day(a.date)
        u = llm.usage(Store.open(), day)
        print(f"{day}: {u}")
    elif a.cmd in ("daily", "automation", "alerts", "todoist", "scores-sync", "sunday"):
        return _p5(a)
    elif a.cmd == "serve":
        import uvicorn

        from .config import load_config

        uvicorn.run("readout.app:app", host=a.host, port=a.port or load_config()["site"]["preview_port"])
    return 0


def _day(s: str | None):
    from datetime import date, datetime

    from .config import local_tz

    if s:
        return date.fromisoformat(s)
    return datetime.now(local_tz(date.today())).date()


def _generate(a: argparse.Namespace) -> int:
    from . import generator
    from .render import render_all
    from .store import Store

    day = _day(a.date)
    st = Store.open()
    try:
        r = generator.generate(day, store=st, force=a.force, lite=a.lite)
    except generator.GenerationError as e:
        print(f"generate {day}: FAILED - {e}")
        return 1
    for line in r.attempts:
        print(f"  note: {line}")
    ed = r.edition
    print(f"generate {day}: {ed.kind} edition No. {ed.masthead.edition_no}, word '{ed.word_wall.word}', "
          f"model {r.model or '-'} -> {r.path.relative_to(r.path.parents[2]) if r.path else '-'}")
    u = r.usage
    print(f"  llm: {u['calls']} calls ({u['cached']} cached), {u['prompt_tokens']} prompt + "
          f"{u['completion_tokens']} completion tokens, ${u['cost_usd']:.4f}")
    if not a.no_render:
        render_all(audio=not a.no_audio)
        generator.mark_published(st, day)
        print(f"  rendered: site/e/{day}/index.html")
    return 0


def edition_link(day) -> str:
    """The clean edition URL. Tokens never go in URLs: readers sign in with Google."""
    from .config import load_config

    return f"{load_config()['site']['base_url'].rstrip('/')}/e/{day.isoformat()}/"


def _link(a: argparse.Namespace) -> int:
    sys.stdout.write(edition_link(_day(a.date)) + "\n")
    return 0


def _edition_token() -> int:
    import secrets as pysecrets
    import shutil
    import subprocess

    from .secrets import _from_gsm, gcp_project

    name = "readout_edition_token"
    project = gcp_project()
    if not project or not shutil.which("gcloud"):
        print(f"{name}: FAILED (no GCP project or gcloud CLI)")
        return 1
    if _from_gsm(name):
        print(f"{name}: OK (already exists)")
        return 0
    token = pysecrets.token_urlsafe(32)
    r = subprocess.run(
        ["gcloud", "secrets", "create", name, f"--project={project}", "--replication-policy=automatic",
         "--data-file=-", "--quiet"],
        input=token, text=True, capture_output=True,
    )
    del token
    print(f"{name}: {'OK (created)' if r.returncode == 0 else 'FAILED'}")
    if r.returncode != 0:
        print("  " + r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else "")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())


def _p5(a: argparse.Namespace) -> int:
    import json
    from datetime import datetime, timezone

    from . import alerts

    if a.cmd == "daily":
        from . import daily

        now = datetime.fromisoformat(a.now) if a.now else None
        if now and now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        rep = daily.run(now=now, day=_day(a.date) if a.date else None, dry_run=a.dry_run,
                        push=not a.no_push, use_todoist=not a.no_todoist)
        print(f"daily {rep.day or '-'}: {rep.action}{'' if rep.ok else ' (with failures, see readout alerts)'}")
        for k, v in rep.steps.items():
            print(f"  {k:16} {v}")
        for n in rep.notes:
            print(f"  note: {alerts.scrub(n)}")
        return 0 if rep.ok else 1
    if a.cmd == "automation":
        from . import schedule

        if a.action in ("arm", "disarm"):
            alerts.set_armed(a.action == "arm")
            alerts.update_status({"armed": a.action == "arm"})
        st = alerts.read_status()
        print(f"automation: {'ARMED' if alerts.armed() else 'disarmed'}")
        print("  next real runs (UTC): " + ", ".join(f"{t:%Y-%m-%d %H:%M}" for t in
                                                     schedule.next_runs(datetime.now(timezone.utc))))
        if st.get("last_run"):
            lr = st["last_run"]
            print(f"  last run: {lr.get('date')} at {lr.get('at')} ok={lr.get('ok')}")
        print(f"  unacknowledged alerts: {len(alerts.read_alerts())}")
        return 0
    if a.cmd == "alerts":
        if a.ack or a.ack_all:
            n = alerts.ack(a.ack, all_=a.ack_all)
            alerts.update_status({})
            print(f"acknowledged {n}")
            return 0
        rows = alerts.read_alerts(include_acked=a.all)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        elif not rows:
            print("no unacknowledged alerts" if not a.all else "no alerts")
        for r in [] if a.json else rows:
            print(f"{r['id']}  {r['level']:8} {r['source']:9} {r.get('date') or '-':10} "
                  f"{'(acked) ' if r.get('ack') else ''}{r['message']}")
        return 0
    if a.cmd == "todoist":
        from . import todoist

        day = _day(a.date)
        try:
            out = todoist.ensure_task(day, dry_run=a.dry_run)
        except todoist.TodoistError as e:
            print(f"todoist {day}: FAILED - {e}")
            return 1
        print(f"todoist {day}: " + json.dumps(out, ensure_ascii=False))
        return 0
    if a.cmd == "scores-sync":
        from . import daily, gitflow
        from .scoring import SUMMARY_DIR

        g = gitflow.Git.from_config()
        done = daily.catch_up_scores(g, SUMMARY_DIR)
        print(f"scores-sync: committed {', '.join(done) or 'nothing'}")
        if done and not a.no_push:
            print(f"  {g.push()}")
        return 0
    if a.cmd == "sunday":
        from .render import render_all
        from .sunday import make_special

        day = _day(a.date)
        ed, notes = make_special(day, cover=not a.no_cover)
        print(f"sunday {day}: {len(ed.sunday.mega_quiz) if ed.sunday else 0} mega-quiz questions, "
              f"{len(ed.sunday.report) if ed.sunday else 0} report rows, cover {ed.sunday.cover_image or '-'}")
        for n in notes:
            print(f"  note: {n}")
        if not a.no_render:
            render_all()
        return 0
    return 2
