"""Phase 1: JSON API for the Next.js frontend."""

import json

from fastapi.testclient import TestClient

from conftest import AUTH
from readout import app as appmod, tts

SAMPLE_DAY = "2026-12-16"


def client(monkeypatch, tmp_path):
    def no_db():
        raise RuntimeError("no db in this test")
    monkeypatch.setattr(appmod, "open_store", no_db)
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path / "audio")
    return TestClient(appmod.app, headers=AUTH)


def test_edition_payload_hides_answers(monkeypatch, tmp_path):
    c = client(monkeypatch, tmp_path)
    r = c.get(f"/api/editions/{SAMPLE_DAY}")
    assert r.status_code == 200
    j = r.json()
    ed = j["edition"]
    assert j["stored"] is False and ed["date"] == SAMPLE_DAY
    assert "model_answer" not in ed["interview"] and ed["interview"]["model_answer_count"] >= 2
    assert "speak" not in ed["read_aloud"] and "demo_stumbles" not in ed["read_aloud"]
    assert j["grid"] and len(j["grid"]) == ed["puzzle"]["grid_size"] and j["words"]
    assert set(j["max"]) >= {"word", "read"}
    assert "word" in j["say"] and j["media"]["clips"] == {}  # no audio built in tmp dir


def test_list_and_errors(monkeypatch, tmp_path):
    c = client(monkeypatch, tmp_path)
    eds = c.get("/api/editions").json()["editions"]
    assert any(e["date"] == SAMPLE_DAY for e in eds) and eds == sorted(eds, key=lambda e: e["date"], reverse=True)
    assert c.get("/api/editions/2001-01-01").status_code == 404
    assert c.get("/api/editions/not-a-date").status_code == 400


def test_media_only_known_names(monkeypatch, tmp_path):
    c = client(monkeypatch, tmp_path)
    d = tmp_path / "audio" / SAMPLE_DAY
    d.mkdir(parents=True)
    (d / "clip-0123456789ab.mp3").write_bytes(b"ID3xxx")
    assert c.get(f"/media/{SAMPLE_DAY}/clip-0123456789ab.mp3").content == b"ID3xxx"
    assert c.get(f"/media/{SAMPLE_DAY}/clip-ffffffffffff.mp3").status_code == 404
    assert c.get(f"/media/{SAMPLE_DAY}/..%2F..%2Fsecret").status_code == 404
    assert c.get(f"/media/{SAMPLE_DAY}/manifest.json").status_code == 404


def test_api_needs_sign_in(monkeypatch, tmp_path):
    client(monkeypatch, tmp_path)
    anon = TestClient(appmod.app, follow_redirects=False)
    assert anon.get(f"/api/editions/{SAMPLE_DAY}").status_code == 401
    assert anon.get("/api/editions").status_code == 401
    assert anon.get(f"/media/{SAMPLE_DAY}/clip-0123456789ab.mp3").status_code == 302


def test_docker_mode_serves_assets_without_legacy_site(monkeypatch):
    """READOUT_LEGACY_SITE=0 (Docker, read-only image): no site/ folder, but the sign-in page CSS still loads."""
    import importlib

    from fastapi.testclient import TestClient

    import readout.app as app_mod

    monkeypatch.setenv("READOUT_LEGACY_SITE", "0")
    try:
        mod = importlib.reload(app_mod)
        c = TestClient(mod.app)
        assert c.get("/assets/css/fonts.css").status_code == 200
        assert c.get("/healthz").status_code == 200
        assert not any(getattr(r, "name", "") == "site" for r in mod.app.routes)
    finally:
        monkeypatch.delenv("READOUT_LEGACY_SITE")
        importlib.reload(app_mod)
