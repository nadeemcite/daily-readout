"""Command line: readout {migrate,dbcheck,secrets,serve,categories,daily,automation,alerts,usage,...}."""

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
    v = sub.add_parser("serve", help="run the FastAPI app")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=None)
    sub.add_parser("wordbank-import", help="one-time, idempotent import of the Lafzi word bank + review log (read-only gh)")
    sub.add_parser("papers-sync", help="refresh content/papers.json from nadeemcite/research-papers")
    sub.add_parser("edition-token", help="create the readout_edition_token secret in Secret Manager if missing")
    u = sub.add_parser("usage", help="LLM tokens + cost for a date")
    u.add_argument("--date")
    ct = sub.add_parser("categories", help="category content: status | generate | evals (see readout/categories/)")
    ct.add_argument("action", choices=["status", "generate", "evals"])
    ct.add_argument("--date", help="generate/status: YYYY-MM-DD (default: today)")
    ct.add_argument("--no-audio", action="store_true")
    ct.add_argument("--category", action="append", help="evals: only this one (repeatable)")
    ct.add_argument("--model", action="append", help="evals: this model instead of the configured ones (repeatable)")
    ct.add_argument("--lang", action="append", help="evals: judge the help in this language, not the English content")
    ct.add_argument("--approve", action="store_true", help="evals: let the nightly job use what passed")
    ct.add_argument("--show", action="store_true", help="evals: also print the generated text")
    # ---- P5 automation
    dl = sub.add_parser("daily", help="the 21:00 job (content, help, audio, cleanup)")
    dl.add_argument("--dry-run", action="store_true", help="show what would happen; write nothing")
    dl.add_argument("--date", help="run for this edition date (skips the 21:00 gate, not the arm switch)")
    dl.add_argument("--now", help="pretend it is this UTC time (ISO), for checking the gate")
    dl.add_argument("--no-audio", action="store_true")
    am = sub.add_parser("automation", help="P5: status | arm | disarm (the timer no-ops while disarmed)")
    am.add_argument("action", choices=["status", "arm", "disarm"])
    al = sub.add_parser("alerts", help="P5: list unacknowledged alerts for Bob (or --all); acknowledge them")
    al.add_argument("--all", action="store_true")
    al.add_argument("--ack", nargs="+", metavar="ID")
    al.add_argument("--ack-all", action="store_true")
    al.add_argument("--json", action="store_true")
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
    elif a.cmd == "usage":
        from . import llm
        from .store import Store

        day = _day(a.date)
        u = llm.usage(Store.open(), day)
        print(f"{day}: {u}")
    elif a.cmd == "categories":
        return _categories(a)
    elif a.cmd in ("daily", "automation", "alerts"):
        return _p5(a)
    elif a.cmd == "serve":
        import uvicorn

        from .config import load_config

        uvicorn.run("readout.app:app", host=a.host, port=a.port or load_config()["site"]["preview_port"])
    return 0


def _categories(a: argparse.Namespace) -> int:
    from .categories import CATEGORIES, LANGS, WRITTEN, evals, run
    from .store import Store

    if a.action == "evals":
        ok = True
        for key in a.category or WRITTEN:
            cat = WRITTEN[key]
            contents = []
            if a.lang:  # explain English that already passed: written by the category's first approved model
                writer = evals.approved(cat, run.settings(key)["models"])
                if not writer:
                    print(f"{key}: approve the English content first")
                    return 1
                contents = [run.write(cat, c, writer)[0] for c in cat.cases]
            for lang in a.lang or [None]:
                for m in a.model or (run.settings("help")["models"][lang] if lang else run.settings(key)["models"]):
                    rep = evals.run_help(cat, contents, lang, m) if lang else evals.run_content(cat, m)
                    print(f"{'PASS' if rep.passed else 'FAIL'} {rep.name:20} {m:22} " +
                          " ".join(f"{k} {rep.score(k)}" for k in evals.PASS), flush=True)
                    for c in rep.cases:
                        if c.error or c.retries or c.judge_caught_bad is False or (c.verdict and c.verdict.problems):
                            print(f"     {c.label}: {c.error or ''} retries {c.retries}"
                                  f"{' JUDGE MISSED THE SPOILED COPY' if c.judge_caught_bad is False else ''} "
                                  f"{c.verdict.problems if c.verdict else ''}")
                        if a.show and c.content:
                            print(f"     {c.label}: {run.dumps(c.content, drop=('speak', 'glossary', 'puzzle'))}")
                    if a.approve and rep.passed:
                        evals.approve(cat, rep, lang)
                    ok &= rep.passed
        return 0 if ok else 1

    st, day = Store.open(), _day(a.date)
    if a.action == "generate":
        res = run.generate(st, day, audio=not a.no_audio)
        for key, r in res.items():
            print(f"  {key:12} {r['result']}")
            for n in r["notes"]:
                print(f"      note: {n}")
        return 0 if all(r["ok"] for r in res.values()) else 1
    for key, cat in WRITTEN.items():
        users = run.users_of(st, key) if key in CATEGORIES else []
        langs = run.langs_of(users)
        spares = st.val("SELECT COUNT(*) FROM content_spares WHERE category = ?", (key,))
        print(f"{key:12} users {len(users)}, help {'/'.join(langs) or '-'}, {day}: "
              f"{'one per question' if key not in CATEGORIES else 'ready' if run.load(st, day, key) else 'none'}, spares {spares}")
        print(f"{'':12} approved: {evals.approved(cat, run.settings(key)['models'])}")
        for lang in LANGS:
            print(f"{'':12} {lang}: {evals.approved(cat, run.settings('help')['models'][lang], lang)}")
    return 0


def _day(s: str | None):
    from datetime import date, datetime

    from .config import local_tz

    if s:
        return date.fromisoformat(s)
    return datetime.now(local_tz(date.today())).date()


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
        rep = daily.run(now=now, day=_day(a.date) if a.date else None, dry_run=a.dry_run, audio=not a.no_audio)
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
    return 2
