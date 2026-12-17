"""'100 Research Papers That Changed AI' (Season 1, github.com/nadeemcite/research-papers).

The list lives in content/papers.json; refresh it with `readout papers-sync` (gh api, read-only).
A paper's number is taken from its folder name (001_word2vec... 100_mamba); the flashback runs
in folder order.
"""

from __future__ import annotations

import json
import re
import subprocess
from base64 import b64decode
from dataclasses import asdict, dataclass

from . import ROOT

REPO = "nadeemcite/research-papers"
PAPERS_FILE = ROOT / "content" / "papers.json"
FOLDER = re.compile(r"^(\d{3})_[a-z0-9-]+$")
ROW = re.compile(r"^\|\s*(\d{3})\s*\|\s*(\d{4})\s*\|\s*\[(.+?)\]\((\d{3}_[^)/]+)/?\)")


@dataclass(frozen=True)
class Paper:
    no: int
    folder: str
    title: str
    year: int
    link: str


def link_for(folder: str) -> str:
    return f"https://github.com/{REPO}/tree/main/{folder}"


def parse(folders: list[str], readme: str) -> list[Paper]:
    """Numbers come from folder names; title/year from the README index table."""
    meta = {m.group(4): (m.group(3), int(m.group(2))) for ln in readme.splitlines() if (m := ROW.match(ln.strip()))}
    out = []
    for f in sorted(x for x in folders if FOLDER.match(x)):
        title, year = meta.get(f, (f.split("_", 1)[1].replace("-", " ").title(), 0))
        out.append(Paper(int(f[:3]), f, title.replace("\\|", "|"), year, link_for(f)))
    nums = [p.no for p in out]
    if nums != list(range(1, len(nums) + 1)):
        raise ValueError("paper folders are not numbered 001..N without gaps")
    return out


def _gh(*args: str) -> str:
    return subprocess.run(["gh", "api", *args], capture_output=True, text=True, check=True, timeout=60).stdout


def sync() -> list[Paper]:
    folders = _gh(f"repos/{REPO}/contents", "--jq", '.[] | select(.type=="dir") | .name').split()
    readme = b64decode(_gh(f"repos/{REPO}/readme", "--jq", ".content")).decode("utf-8")
    papers = parse(folders, readme)
    PAPERS_FILE.write_text(json.dumps([asdict(p) for p in papers], indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return papers


def load() -> list[Paper]:
    return [Paper(**d) for d in json.loads(PAPERS_FILE.read_text(encoding="utf-8"))]


def next_paper(last_no: int | None) -> Paper:
    """Next paper in folder order after `last_no` (wraps to #1 after the last one)."""
    papers = load()
    i = 0 if last_no is None else next((k + 1 for k, p in enumerate(papers) if p.no == last_no), 0)
    return papers[i % len(papers)]
