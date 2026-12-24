import pytest

from readout import render
from readout.puzzles import word_search
from readout.schema import Edition


@pytest.fixture(scope="module")
def editions():
    return {p.stem: render.load_edition(p) for p in sorted(render.CONTENT_DIR.glob("*.json"))}


def test_samples_validate(editions):
    assert "2026-12-16" in editions and editions["2026-12-16"].kind == "regular"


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


def test_app_serves():
    from fastapi.testclient import TestClient

    from readout.app import app

    c = TestClient(app)
    assert c.get("/healthz").json() == {"status": "ok"}
    assert c.get("/assets/css/fonts.css").status_code == 200  # the sign-in page's fonts
    assert c.get("/assets/js/edition.js").status_code == 404  # the old HTML site is gone
