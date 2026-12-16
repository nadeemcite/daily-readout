"""Command line: readout {migrate,dbcheck,secrets,render,tts,serve}."""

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
            m = tts.build_read_audio(ed, force=a.force)
            print(f"{ed.date}: {m['file']} {m['duration']:.0f}s audio, voice {m['voice']}, {time.time() - t0:.0f}s")
    elif a.cmd == "serve":
        import uvicorn

        from .config import load_config

        uvicorn.run("readout.app:app", host=a.host, port=a.port or load_config()["site"]["preview_port"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
