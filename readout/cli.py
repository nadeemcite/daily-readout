"""Command line: readout {migrate,dbcheck,secrets,render,tts,serve,generate,wordbank-import,papers-sync,edition-token,link,usage}."""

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
    t = sub.add_parser("tts", help="(re)build Phonon Read-Aloud audio")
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
    lk = sub.add_parser("link", help="print the edition link for a date (token only with --with-token)")
    lk.add_argument("--date", help="YYYY-MM-DD (default: today)")
    lk.add_argument("--with-token", action="store_true",
                    help="include ?t=<token> (writes to stdout only; do not paste it into logs)")
    an = sub.add_parser("animate", help="P4: add animation fields to an existing edition (one model call), then render")
    an.add_argument("--date", help="YYYY-MM-DD (default: today)")
    an.add_argument("--no-render", action="store_true")
    u = sub.add_parser("usage", help="LLM tokens + cost for a date")
    u.add_argument("--date")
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
            if ed.read_aloud is None:
                continue
            t0 = time.time()
            m = tts.build_read_audio(ed, force=a.force)
            print(f"{ed.date}: {m['file']} {m['duration']:.0f}s audio, voice {m['voice']}, {time.time() - t0:.0f}s")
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
    elif a.cmd == "usage":
        from . import llm
        from .store import Store

        day = _day(a.date)
        u = llm.usage(Store.open(), day)
        print(f"{day}: {u}")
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


def edition_link(day, *, with_token: bool = False) -> str:
    from urllib.parse import quote

    from . import auth
    from .config import load_config

    url = f"{load_config()['site']['base_url'].rstrip('/')}/e/{day.isoformat()}/"
    if with_token:
        tok = auth.edition_token()
        if not tok:
            raise RuntimeError("readout_edition_token is not configured")
        url += f"?t={quote(tok, safe='')}"
    return url


def _link(a: argparse.Namespace) -> int:
    day = _day(a.date)
    try:
        url = edition_link(day, with_token=a.with_token)
    except RuntimeError as e:
        print(f"link: FAILED - {e}", file=sys.stderr)
        return 1
    if a.with_token and sys.stdout.isatty():
        print("(contains the edition token: share privately, never in logs)", file=sys.stderr)
    sys.stdout.write(url + "\n")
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
