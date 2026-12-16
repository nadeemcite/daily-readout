"""One-off: download the Google Fonts we use (latin + latin-ext, woff2) into static/fonts/
and write static/css/fonts.css, so pages make no requests to Google. All fonts are SIL OFL 1.1."""

import hashlib
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = ("https://fonts.googleapis.com/css2?family=Fredoka:wght@500;600;700"
       "&family=Nunito:ital,wght@0,400;0,600;0,800;1,400&family=Patrick+Hand&display=swap")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
KEEP = {"latin", "latin-ext"}


def get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30).read()


def main() -> int:
    css = get(URL).decode()
    out_dir = ROOT / "static" / "fonts"
    out_dir.mkdir(parents=True, exist_ok=True)
    blocks = re.findall(r"/\* ([\w-]+) \*/\s*(@font-face \{.*?\})", css, re.S)
    out = ["/* Self-hosted Google Fonts (SIL Open Font License 1.1). Regenerate: python scripts/fetch_fonts.py */"]
    for subset, block in blocks:
        if subset not in KEEP:
            continue
        family = re.search(r"font-family: '([^']+)'", block).group(1)
        src = re.search(r"url\((https://[^)]+\.woff2)\)", block).group(1)
        name = f"{family.lower().replace(' ', '-')}-{subset}-{hashlib.sha1(src.encode()).hexdigest()[:8]}.woff2"
        if not (out_dir / name).exists():
            (out_dir / name).write_bytes(get(src))
        out.append(block.replace(src, f"../fonts/{name}"))
    (ROOT / "static" / "css" / "fonts.css").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(out) - 1} @font-face rules, {len(list(out_dir.glob('*.woff2')))} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
