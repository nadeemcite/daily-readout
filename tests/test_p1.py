import json
import re

import pytest

from readout import render
from readout.puzzles import word_search
from readout.schema import Edition

SECTIONS = ["word", "tech", "interview", "read", "puzzles", "comic", "flashback", "done", "wish"]


@pytest.fixture(scope="module")
def editions():
    return {p.stem: render.load_edition(p) for p in sorted(render.CONTENT_DIR.glob("*.json"))}


def test_samples_validate(editions):
    assert {"2026-12-16", "2026-12-20"} <= set(editions)
    assert editions["2026-12-20"].sunday is not None


def test_word_search_deterministic_and_complete():
    words = ["METICULOUS", "CACHE", "TOKEN", "OCTOPUS", "EMBED"]
    g1, p1 = word_search(words, 11, "2026-12-16")
    g2, _ = word_search(words, 11, "2026-12-16")
    assert g1 == g2
    for p in p1:
        assert "".join(g1[r][c] for r, c in p.cells()) == p.word


def test_read_aloud_length_enforced(editions):
    raw = editions["2026-12-16"].model_dump(mode="json")
    raw["read_aloud"]["text"] = "too short"
    with pytest.raises(ValueError):
        Edition.model_validate(raw)


def test_rendered_html_has_all_sections(tmp_path, editions):
    for ed in editions.values():
        html = render.render_edition(ed, tmp_path).read_text()
        for s in SECTIONS:
            assert f'id="{s}"' in html
        assert ("id=\"sunday\"" in html) == (ed.sunday is not None)
        data = json.loads(re.search(r'id="edition-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        assert data["word"] == ed.word_wall.word and len(data["words"]) == len(ed.puzzle.word_search)


def test_highlight_escapes():
    out = str(render.highlight("<b>meticulous</b> Meticulous", "meticulous"))
    assert "<b>" not in out and out.count("<mark>") == 2


def test_app_serves(tmp_path):
    from fastapi.testclient import TestClient
    from readout.app import app
    render.render_all()
    from conftest import AUTH

    c = TestClient(app)
    assert c.get("/healthz").json() == {"status": "ok"}
    assert c.get("/e/2026-12-16/", headers=AUTH).status_code == 200
    assert c.get("/assets/js/edition.js").status_code == 200


def test_curiosity_box_posts_to_api(tmp_path, editions):
    html = render.render_edition(editions["2026-12-16"], tmp_path).read_text()
    assert "Kuch naya jaanna hai?" in html
    assert 'action="/api/wish"' in html and 'data-demo' not in html
    assert 'value="normal"' in html and 'value="high"' in html
    assert "2 wishes in the queue" in html
    assert "todoist" not in html.lower()
