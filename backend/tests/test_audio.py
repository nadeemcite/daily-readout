"""Every voice on the page is Phonon: pre-built clips, or the local audio server on demand.
The browser's own speech voice (speechSynthesis) must never come back."""

import json
import re
import urllib.error
from datetime import date as date_
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from readout import ROOT, audio_server, tts
from readout import app as appmod
from readout.render import CONTENT_DIR, _env, build_context, load_edition

from conftest import AUTH

SAMPLE = sorted(CONTENT_DIR.glob("*.json"))[0]


def test_no_browser_voice_anywhere():
    for p in [*(ROOT / "static").rglob("*.js"), *(ROOT / "templates").rglob("*.j2")]:
        if p.name == "tech3d.js":  # bundled three.js, no speech
            continue
        src = p.read_text(encoding="utf-8")
        assert "speechSynthesis" not in src and "SpeechSynthesisUtterance" not in src, p


def test_every_speak_button_has_phonon_text():
    ed = load_edition(SAMPLE)
    ctx = build_context(ed)
    client = json.loads(ctx["client_json"])
    html = _env().get_template("edition.html.j2").render(**ctx)
    keys = set(re.findall(r'data-clip="([^"]+)"', html))
    assert keys == {"word", "wordSlow", "story", "ex0", "ex1"}
    assert len(re.findall(r'class="[^"]*btn-speak', html)) == len(re.findall(r'data-clip="', html))
    assert keys <= set(client["say"])  # with no clip built, the page can still ask the audio server
    assert "data-say=" not in html and "data-rate=" not in html


def test_clip_names_are_content_hashes():
    ed = load_edition(SAMPLE)
    t = tts.clip_texts(ed)
    assert t["word"][0] == t["wordSlow"][0] and t["wordSlow"][1] == tts.SLOW_TEMPO
    assert tts.clip_name(*t["word"]) != tts.clip_name(*t["wordSlow"])
    assert tts.clip_name("Hello.", None) == tts.clip_name("Hello.", None)


@pytest.fixture
def srv(tmp_path, monkeypatch):
    calls = []

    def fake_post(url, body, headers):
        calls.append((url, body, headers))
        return b"ID3" + b"\0" * 400

    monkeypatch.setattr(audio_server, "CACHE", tmp_path / "ondemand")
    monkeypatch.setattr(audio_server, "_post", fake_post)
    monkeypatch.delenv("READOUT_AUDIO_SERVER_URL", raising=False)
    monkeypatch.delenv("READOUT_AUDIO_SERVER_TOKEN", raising=False)
    audio_server._token.cache_clear()
    yield calls
    audio_server._token.cache_clear()


def test_ondemand_local_server_phonon_cached(srv):
    a = audio_server.speak("  Hello   there ")
    b = audio_server.speak("Hello there")
    assert a == b and len(srv) == 1  # second call is a cache hit
    url, body, headers = srv[0]
    assert url == "http://127.0.0.1:8430/v1/audio/speech"
    assert body["model"] == "phonon" and body["input"] == "Hello there" and body["response_format"] == "mp3"
    assert body["voice"] == tts.settings()["voice"] and body["seed"] == tts.settings()["seed"]
    assert "Authorization" not in headers  # localhost needs no token


def test_ondemand_remote_needs_token(srv, monkeypatch):
    monkeypatch.setenv("READOUT_AUDIO_SERVER_URL", "https://audio.example.test/")
    with pytest.raises(audio_server.AudioServerError):
        audio_server.speak("Hi")
    monkeypatch.setenv("READOUT_AUDIO_SERVER_TOKEN", "tok-not-real")
    audio_server._token.cache_clear()
    audio_server.speak("Hi")
    url, _, headers = srv[-1]
    assert url == "https://audio.example.test/v1/audio/speech" and headers["Authorization"] == "Bearer tok-not-real"


def test_ondemand_errors(srv, monkeypatch):
    with pytest.raises(audio_server.AudioServerError) as e:
        audio_server.speak("x" * (audio_server.MAX_CHARS + 1))
    assert e.value.status == 400

    def busy(*_):
        raise urllib.error.HTTPError("u", 429, "busy", {}, None)

    monkeypatch.setattr(audio_server, "_post", busy)
    with pytest.raises(audio_server.AudioServerError) as e:
        audio_server.speak("Busy now")
    assert e.value.status == 429

    def down(*_):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(audio_server, "_post", down)
    with pytest.raises(audio_server.AudioServerError) as e:
        audio_server.speak("Down now")
    assert e.value.status == 503


def test_api_speak(srv, monkeypatch):
    monkeypatch.setattr(appmod, "SPEAK_LIMIT", appmod.RateLimiter(((2, 600),)))
    c = TestClient(appmod.app, headers=AUTH)
    r = c.post("/api/speak", json={"text": "Cathartic."})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
    assert c.post("/api/speak", json={"text": "x", "voice": "other"}).status_code == 400
    assert c.post("/api/speak", json={"text": "Again."}).status_code == 200
    assert c.post("/api/speak", json={"text": "Third."}).status_code == 429
    anon = TestClient(appmod.app)
    assert anon.post("/api/speak", json={"text": "Hi"}).status_code == 401


# ---------------------------------------------------------------- tap a story word: Phonon audio + meaning
from readout import glossary  # noqa: E402
from readout.speech import bare, story_words  # noqa: E402


def test_word_keys():
    assert bare("“Hello,") == "hello" and bare("it's") == "it's" and bare("state-of-the-art.") == "state-of-the-art"
    assert story_words("The AI said: the AI is 23 — fine!") == {"the": "The", "ai": "AI", "said": "said",
                                                               "is": "is", "fine": "fine"}


def test_every_story_word_has_a_phonon_clip_key():
    ed = load_edition(SAMPLE)
    ctx = build_context(ed)
    client = json.loads(ctx["client_json"])
    html = _env().get_template("edition.html.j2").render(**ctx)
    story = html.split('id="story"', 1)[1].split("</div>", 1)[0]
    keys = set(re.findall(r'data-w="([^"]*)"', story))
    lettered = {k for k in keys if any(c.isalpha() for c in k)}
    assert lettered and all(f"w:{k}" in client["say"] for k in lettered)
    assert client["say"]["w:" + next(iter(lettered))].endswith(".")


def _gloss_transport(calls, drop=0):
    def t(body):
        calls.append(body)
        user = body["messages"][1]["content"]
        words = re.findall(r"^- (.+)$", user.split("Words:\n", 1)[1], re.M)
        items = [{"word": w, "pos": "noun", "meaning": f"meaning of {w.lower()}"} for w in words[drop:]]
        return {"message": {"content": json.dumps({"words": items})}, "prompt_eval_count": 1, "eval_count": 1,
                "done_reason": "stop"}
    return t


def test_glossary_make_and_backfill(tmp_path, monkeypatch):
    from readout import llm, render
    from readout.store import Store

    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "llm-cache")
    ed = load_edition(SAMPLE)
    calls = []
    g = glossary.make(ed, day=ed.date, transport=_gloss_transport(calls), models=["m1", "m2"])
    assert len(calls) == 1 and set(g) == set(story_words(ed.read_aloud.text))
    # too many words missing -> retry with the next model, then GenerationError
    from readout.generator import GenerationError

    calls.clear()
    with pytest.raises(GenerationError):
        glossary.make(ed, day=ed.date, transport=_gloss_transport(calls, drop=40), models=["m3", "m4"])
    assert [c["model"] for c in calls] == ["m3", "m4"]  # first model, then ONE retry

    # backfill writes into the file that holds read_aloud (follows `extends`) and the page gets it
    content = tmp_path / "editions"
    content.mkdir()
    base = json.loads(SAMPLE.read_text())
    base["read_aloud"].pop("glossary", None)  # start from an edition without one
    (content / SAMPLE.name).write_text(json.dumps(base))
    child = {"extends": SAMPLE.stem, "date": "2026-12-20", "kind": base.get("kind", "regular")}
    (content / "2026-12-20.json").write_text(json.dumps(child))
    monkeypatch.setattr(render, "CONTENT_DIR", content)
    st = Store.open(f"sqlite:///{tmp_path / 'db.sqlite3'}")
    new, n = glossary.backfill(date_(2026, 12, 20), store=st, transport=_gloss_transport([]))
    assert n == len(story_words(ed.read_aloud.text)) and new.read_aloud.glossary
    assert "glossary" in json.loads((content / SAMPLE.name).read_text())["read_aloud"]
    assert "read_aloud" not in json.loads((content / "2026-12-20.json").read_text())
    client = json.loads(build_context(new)["client_json"])
    k = next(iter(client["gloss"]))
    assert client["gloss"][k]["meaning"] == f"meaning of {k}"


def test_tooltip_is_click_only():
    js = (ROOT / "static" / "js" / "edition.js").read_text(encoding="utf-8")
    block = js.split("tap a word -> hear it", 1)[1].split("Comic: panels", 1)[0]
    assert 'story.addEventListener("click"' in block and "playClip(`w:${key}`" in block
    assert "mouseover" not in block and "mouseenter" not in block and "pointerenter" not in block


# ---------------------------------------------------------------- ElevenLabs Scribe: verbatim STT + fluency
from readout import grading  # noqa: E402


def test_fluency_counts_fillers_pauses_pace():
    W = lambda w, s, e: {"word": w, "start": s, "end": e}  # noqa: E731
    words = [W("So,", 0, .3), W("um,", .4, .6), W("the", .7, .8), W("the", .9, 1.0), W("robot", 1.1, 1.5),
             W("Hmm.", 2.5, 2.8), W("opened", 2.9, 3.3)]
    f = grading.fluency(words)
    assert f["fillers"] == 2 and f["filler_words"] == {"um": 1, "hmm": 1}
    assert f["long_pauses"] == 1 and f["longest_pause"] == 1.0 and f["repeats"] == 1
    assert grading.fluency([]) == {}


def test_elevenlabs_response_mapping(monkeypatch):
    payload = {"text": "So, um, hi.", "words": [
        {"text": "So,", "start": 0, "end": .3, "type": "word"}, {"text": " ", "start": .3, "end": .4, "type": "spacing"},
        {"text": "um,", "start": .4, "end": .6, "type": "word"}, {"text": "(laughs)", "start": .6, "end": 1, "type": "audio_event"},
        {"text": "hi.", "start": 1, "end": 1.2, "type": "word"}]}
    sent = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, *a): return json.dumps(payload).encode()

    def fake_open(req, timeout):
        sent.update(url=req.full_url, headers=dict(req.header_items()), body=req.data)
        return R()

    monkeypatch.setenv("READOUT_ELEVENLABS_API_KEY", "xi-not-real")
    monkeypatch.setattr(grading.urllib.request, "urlopen", fake_open)
    d = grading._elevenlabs_transport(b"audio", "audio/webm")
    assert [w["word"] for w in d["words"]] == ["So,", "um,", "hi."] and d["events"][0]["word"] == "(laughs)"
    assert sent["headers"]["Xi-api-key"] == "xi-not-real" and b"scribe_v3" in sent["body"]
    assert b'name="no_verbatim"\r\n\r\nfalse' in sent["body"] and d["duration"] == 1.2
