"""The 3-commit flow to the PUBLIC repo (nadeemcite/daily-readout, branch main).

Privacy: the repo is public, and editions carry words from Nadeem's personal word bank, so editions,
answers and review data are NEVER committed. Only public-safe derived files under public/ are:

  commit 1 "content"  public/editions/<date>.json  metadata only (edition no., kind, sections, tech term,
                                                   paper, counts, model); no English words, no meanings
  commit 2 "assets"   public/assets/<date>.json    hashes/sizes of the rendered page, audio and bundles
                      public/covers/<date>.webp    Sunday only: the OpenAI cover (prompt has no personal words)
  commit 3 "score"    public/scores/<date>.json    numbers-only score summary after he submits

Commits are authored by the repo's git config (Nadeem Sajjad); pushes go through the normal credential
helper and the global pre-push hook (account check). Never --no-verify. Only the given paths are
committed (`git commit -- <paths>`), so unrelated work in the tree is never swept in.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from . import ROOT
from .alerts import locked, scrub
from .config import load_config
from .schema import Edition

FORBIDDEN_KEYS = {"word", "words", "meaning", "example", "examples", "answer", "answers", "text",
                  "feedback", "transcript", "hinglish_hint", "sentence"}


class GitError(RuntimeError):
    pass


def settings(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    a = (cfg or load_config()).get("automation") or {}
    repo = Path(a.get("repo") or ".")
    return {"repo": repo if repo.is_absolute() else (ROOT / repo).resolve(), "remote": a.get("remote", "origin"),
            "branch": a.get("branch", "main"), "public_dir": a.get("public_dir", "public")}


@dataclass
class Git:
    repo: Path
    remote: str = "origin"
    branch: str = "main"
    public_dir: str = "public"

    @classmethod
    def from_config(cls) -> "Git":
        s = settings()
        return cls(s["repo"], s["remote"], s["branch"], s["public_dir"])

    @property
    def public(self) -> Path:
        return self.repo / self.public_dir

    def run(self, *args: str, check: bool = True, timeout: int = 120) -> subprocess.CompletedProcess[str]:
        p = subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True, timeout=timeout)
        if check and p.returncode != 0:
            raise GitError(scrub(f"git {args[0]} failed ({p.returncode}): {(p.stderr or p.stdout).strip()[:400]}"))
        return p

    def current_branch(self) -> str:
        return self.run("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def commit(self, paths: list[Path], message: str) -> str | None:
        """Commit exactly these paths on the configured branch. None if nothing changed."""
        with locked():
            if (b := self.current_branch()) != self.branch:
                raise GitError(f"repo is on branch '{b}', not '{self.branch}'; daily commit skipped")
            rel = [str(p.resolve().relative_to(self.repo.resolve())) for p in paths]
            self.run("add", "--", *rel)
            if self.run("diff", "--cached", "--quiet", "--", *rel, check=False).returncode == 0:
                return None
            self.run("commit", "-q", "-m", message, "--", *rel)
            return self.run("rev-parse", "HEAD").stdout.strip()

    def unpushed(self) -> int:
        p = self.run("rev-list", "--count", f"{self.remote}/{self.branch}..{self.branch}", check=False)
        return int(p.stdout.strip() or 0) if p.returncode == 0 else -1

    def push(self) -> str:
        """Push the branch (hooks run; never --no-verify). Returns a short status line."""
        with locked():
            p = self.run("push", "-q", self.remote, f"{self.branch}:{self.branch}", check=False, timeout=180)
            if p.returncode != 0:
                raise GitError(scrub(f"push failed ({p.returncode}): {(p.stderr or p.stdout).strip()[-400:]}"))
            return "pushed"


# ---------------------------------------------------------------- public-safe files
def _topic_terms() -> set[str]:
    from .picker import load_topics

    return {t["term"] for topic in load_topics() for t in topic["terms"]}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def public_meta(ed: Edition, *, model: str | None = None) -> dict[str, Any]:
    """Commit-1 content: what kind of edition went out, without a single personal word."""
    sections = [k for k in ("word_wall", "tech_word", "interview", "read_aloud", "puzzle", "comic", "flashback",
                            "asked", "sunday") if getattr(ed, k, None) is not None]
    w = ed.word_wall
    meta: dict[str, Any] = {
        "date": ed.date.isoformat(), "edition_no": ed.masthead.edition_no, "kind": ed.kind,
        "sections": sections, "model": model,
        "word_source": w.source,  # 'lafzi' (from the word bank) or 'new' - never the word itself
        # only a term from the public topic list (a wish-derived term is his own question: never published)
        "tech_term": ed.tech_word.term if ed.tech_word and ed.tech_word.term in _topic_terms() else None,
        "tech_animation": ed.tech_word.animation if ed.tech_word else None,
        "paper": ed.flashback.paper if ed.flashback else None,
        "counts": {
            "puzzle_words": len(ed.puzzle.word_search),
            "quiz": len(ed.puzzle.quiz), "spot": len(ed.puzzle.spot_the_wrong_word),
            "comic_panels": len(ed.comic.panels) if ed.comic else 0,
            "read_aloud_words": len(ed.read_aloud.text.split()) if ed.read_aloud else 0,
            "mega_quiz": len(ed.sunday.mega_quiz) if ed.sunday else 0,
        },
        "wish_answered": ed.asked is not None,
    }
    assert_public(meta)
    return meta


def public_assets(ed: Edition, site_dir: Path, static_dir: Path, *, cover: Path | None = None) -> dict[str, Any]:
    """Commit-2 content: a manifest of what was published (hashes + sizes), not the content itself."""
    page = site_dir / "e" / ed.date.isoformat()
    files = {}
    for f in sorted(page.glob("*")) if page.is_dir() else []:
        if f.is_file():
            files[f.name] = {"sha256": _sha(f)[:16], "bytes": f.stat().st_size}
    bundles = {}
    for rel in ("js/edition.js", "js/tech3d.js", "css/edition.css"):
        f = static_dir / rel
        if f.is_file():
            bundles[rel] = {"sha256": _sha(f)[:16], "bytes": f.stat().st_size}
    out = {"date": ed.date.isoformat(), "edition_no": ed.masthead.edition_no, "page": files, "bundles": bundles,
           "cover": cover.name if cover else None}
    assert_public(out)
    return out


def public_score(summary: dict[str, Any]) -> dict[str, Any]:
    from .scoring import public_summary

    out = public_summary(summary)
    assert_public(out)
    return out


def assert_public(obj: Any, _path: str = "") -> None:
    """Belt and braces: refuse to write anything that looks like personal content."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_KEYS and not (k == "words" and isinstance(v, dict)
                                            and all(isinstance(x, int) for x in v.values())):
                raise ValueError(f"public file must not contain '{_path}{k}'")
            assert_public(v, f"{_path}{k}.")
    elif isinstance(obj, list):
        for v in obj:
            assert_public(v, _path)


def write_json(path: Path, obj: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def commit_content(g: Git, ed: Edition, model: str | None) -> str | None:
    p = write_json(g.public / "editions" / f"{ed.date.isoformat()}.json", public_meta(ed, model=model))
    return g.commit([p], f"Edition No. {ed.masthead.edition_no} ({ed.date.isoformat()}, {ed.kind}): content log")


def commit_assets(g: Git, ed: Edition, site_dir: Path, static_dir: Path, cover: Path | None = None) -> str | None:
    paths = []
    if cover and cover.is_file():
        dest = g.public / "covers" / f"{ed.date.isoformat()}{cover.suffix}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(cover.read_bytes())
        paths.append(dest)
    man = public_assets(ed, site_dir, static_dir, cover=paths[0] if paths else None)
    paths.insert(0, write_json(g.public / "assets" / f"{ed.date.isoformat()}.json", man))
    return g.commit(paths, f"Edition No. {ed.masthead.edition_no} ({ed.date.isoformat()}): published assets manifest"
                    + (" + Sunday cover" if len(paths) > 1 else ""))


def commit_score(g: Git, summary: dict[str, Any]) -> str | None:
    d = summary["date"]
    p = write_json(g.public / "scores" / f"{d}.json", public_score(summary))
    return g.commit([p], f"Score {summary.get('score')}/{summary.get('max')} ({summary.get('pct')}%) for {d}")


def scores_pending(g: Git, summary_dir: Path) -> list[date]:
    """Score summaries written by the app whose public copy is missing or different (catch-up for commit 3)."""
    out = []
    for f in sorted(summary_dir.glob("*.json")) if summary_dir.is_dir() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        pub = g.public / "scores" / f.name
        want = json.dumps(public_score(s), ensure_ascii=False, indent=2) + "\n"
        if not pub.is_file() or pub.read_text(encoding="utf-8") != want:
            out.append(date.fromisoformat(f.stem))
    return out
