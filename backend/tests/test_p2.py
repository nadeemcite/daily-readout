"""P2: word bank import + SR, picker rules, puzzles, LLM client, generator (retry/lite), /api/wish, auth, fonts.
All fixtures are synthetic (the real word bank is personal and lives only in the DB)."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import pytest

from readout import auth, generator, llm, papers, picker, render, wordbank
from readout.puzzles import PuzzleWord, build_puzzle, uses_word
from readout.store import Store

BANK = """# Word bank
| Word | Meaning | Example | Added | Reviews | Last reviewed | Next due |
|---|---|---|---|---|---|---|
| lumen | a unit of light | The lamp gives one lumen of light. | 2026-10-01 | 2 | 2026-10-10 | 2026-10-13 |
| quorum | the minimum number of members needed | We had a quorum, so the vote went ahead. | 2026-10-01 | 1 | 2026-10-10 | 2026-10-11 |
| zenith | the highest point | Her career reached its zenith last year. | 2026-10-02 | 0 | | 2026-10-12 |
| verdant | (draft) green with plants | The verdant hills looked fresh after rain. | 2026-10-03 | 0 | | 2026-10-14 |
| pithy | short and full of meaning | His pithy reply made us laugh. | 2026-10-03 | 0 | | 2026-10-20 |
| candor | honesty in speech | I liked the candor of her answer. | 2026-10-04 | 0 | | 2026-10-25 |
| SLA | service level agreement | The SLA promises an answer in a day. | 2026-10-04 | 0 | | 2026-10-30 |
"""
LOG = """# Review log
- 2026-10-09 (evening): new words lumen and quorum taught. Results pending.
- 2026-10-10: lumen close. quorum missed. zenith in the queue, due today.
- 2026-10-11: quorum and lumen reviewed. Both correct.
"""


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LOG_FILE", tmp_path / "llm.jsonl")
    monkeypatch.setattr(generator, "CONTENT_DIR", tmp_path / "editions")
    (tmp_path / "editions").mkdir()
    monkeypatch.setattr(generator, "_token_hash", lambda: "h" * 64)
    s = Store.open(f"sqlite:///{tmp_path / 'r.sqlite3'}")
    yield s
    s.close()


# ---------------------------------------------------------------- word bank + spaced repetition
def test_next_review_lafzi_rules():
    assert wordbank.next_review(2, "missed") == (0, 1)
    assert wordbank.next_review(1, "close") == (1, 3)
    assert [wordbank.next_review(s, "correct") for s in (0, 1, 2, 3)] == [(1, 7), (2, 14), (3, 30), (3, 30)]


def test_parse_bank_and_log():
    bank = wordbank.parse_bank(BANK)
    assert [b.word for b in bank][:3] == ["lumen", "quorum", "zenith"]
    assert bank[3].draft and bank[3].meaning == "green with plants" and not bank[0].draft
    ev = wordbank.parse_log(LOG, [b.word for b in bank])
    taught = sorted(e.word for e in ev if e.kind == "taught")
    graded = {(e.on.isoformat(), e.word): e.result for e in ev if e.kind == "review"}
    assert taught == ["lumen", "quorum"]
    assert graded == {("2026-10-10", "lumen"): "close", ("2026-10-10", "quorum"): "missed",
                      ("2026-10-11", "quorum"): "correct", ("2026-10-11", "lumen"): "correct"}


def test_import_is_idempotent_and_replays_results(st):
    s1 = wordbank.import_bank(st, BANK, LOG)
    assert s1["inserted"] == 7 and s1["reviews"] == 6
    s2 = wordbank.import_bank(st, BANK, LOG)
    assert s2 == {"words": 7, "inserted": 0, "existing": 7, "reviews": 0}
    q = st.one("SELECT stage, last_result, times_correct, due_date FROM words WHERE word = 'quorum'")
    assert (q["stage"], q["last_result"], q["times_correct"], str(q["due_date"])) == (1, "correct", 1, "2026-10-11")
    assert st.val("SELECT COUNT(*) FROM word_reviews") == 6


def test_record_result_wrong_word_comes_back_next_day(st):
    wordbank.import_bank(st, BANK, LOG)
    wid = st.val("SELECT id FROM words WHERE word = 'zenith'")
    assert wordbank.record_result(st, wid, "missed", date(2026, 12, 18)) == date(2026, 12, 19)
    assert wordbank.record_result(st, wid, "correct", date(2026, 12, 19)) == date(2026, 12, 26)
    assert wordbank.record_result(st, wid, "close", date(2026, 12, 26)) == date(2026, 12, 29)


# ---------------------------------------------------------------- picker
def test_pick_words_missed_first_then_most_overdue(st):
    wordbank.import_bank(st, BANK, LOG)
    st.run("UPDATE words SET last_result = 'missed' WHERE word = 'pithy'")
    main, others = picker.pick_words(st, date(2026, 12, 18))
    assert main.word == "pithy"
    assert [o.word for o in others][:3] == ["quorum", "zenith", "lumen"]
    assert len(others) == 4 and all(picker.is_puzzle_word(o.word) for o in others)


def test_word_skipped_while_awaiting_grade(st):
    wordbank.import_bank(st, BANK, LOG)
    day = date(2026, 12, 18)
    main, _ = picker.pick_words(st, day)
    eid = st.insert("INSERT INTO editions (edition_date, edition_no, content) VALUES (?, 1, '{}')",
                    ((day - timedelta(days=1)).isoformat(),))
    st.run("INSERT INTO items (edition_id, section, kind, word_id, payload) VALUES (?, 'word_wall', 'word', ?, '{}')",
           (eid, main.id))
    nxt, _ = picker.pick_words(st, day)
    assert nxt.word != main.word


def test_future_dated_edition_word_and_term_not_reused(st):
    # an edition made ahead of time for the 18th must not give its word/term to the 17th as well
    wordbank.import_bank(st, BANK, LOG)
    d17, d18 = date(2026, 12, 17), date(2026, 12, 18)
    w18, _ = picker.pick_words(st, d18)
    t18 = picker.pick_topic(st, d18)
    eid = _edition(st, d18, tech_word={"topic": t18.id, "term": t18.term})
    st.run("INSERT INTO items (edition_id, section, kind, word_id, payload) VALUES (?, 'word_wall', 'word', ?, '{}')",
           (eid, w18.id))
    w17, _ = picker.pick_words(st, d17)
    t17 = picker.pick_topic(st, d17)
    assert w17.word != w18.word
    assert (t17.id, t17.term) != (t18.id, t18.term)


def _edition(st, day, **items):
    eid = st.insert("INSERT INTO editions (edition_date, edition_no, content) VALUES (?, ?, '{}')",
                    (day.isoformat(), int(st.val("SELECT COUNT(*) FROM editions")) + 1))
    for section, payload in items.items():
        st.run("INSERT INTO items (edition_id, section, kind, payload) VALUES (?, ?, 'x', ?)",
               (eid, section, json.dumps(payload)))
    return eid


def test_topic_order_terms_and_revisit(st):
    topics = picker.load_topics()
    d0 = date(2026, 12, 10)
    t = picker.pick_topic(st, d0)
    assert (t.id, t.term, t.revisit) == (topics[0]["id"], topics[0]["terms"][0]["term"], False)
    _edition(st, d0, tech_word={"topic": t.id, "term": t.term}, interview={"topic": t.id, "angle": t.angle})
    t1 = picker.pick_topic(st, d0 + timedelta(days=1))
    assert t1.id == topics[1]["id"]
    # weak Arena score (< 3/5) on day 0 -> that topic comes back 3 days later, as a revisit
    iid = st.val("SELECT id FROM items WHERE section = 'interview'")
    st.run("INSERT INTO responses (edition_id, item_id, answer, score, max_score, user_id) VALUES (1, ?, '{}', 1, 5, (SELECT id FROM users WHERE is_owner = 1))", (iid,))
    t3 = picker.pick_topic(st, d0 + timedelta(days=3))
    assert t3.id == topics[0]["id"] and t3.revisit and t3.term != t.term


def test_paper_flashback_runs_in_folder_order(st):
    assert picker.pick_paper(st, date(2026, 12, 18)).no == 1
    _edition(st, date(2026, 12, 17), flashback={"series_no": 20})
    p = picker.pick_paper(st, date(2026, 12, 18))
    assert p.no == 21 and p.folder.startswith("021_") and p.link.endswith("/tree/main/" + p.folder)
    assert papers.next_paper(100).no == 1


def test_papers_parse_numbers_from_folders():
    readme = "| 001 | 2013 | [Word2Vec](001_word2vec/) |\n| 002 | 2014 | [GloVe](002_glove/) |"
    ps = papers.parse(["002_glove", "001_word2vec"], readme)
    assert [(p.no, p.title, p.year) for p in ps] == [(1, "Word2Vec", 2013), (2, "GloVe", 2014)]
    with pytest.raises(ValueError):
        papers.parse(["001_word2vec", "003_x"], readme)


def test_theme_by_weekday():
    assert picker.theme_for(date(2026, 12, 14)) == "AI news"  # Monday
    assert picker.theme_for(date(2026, 12, 18)) == picker.THEMES[4]


def _wish(st, text, added, priority="normal"):
    return st.insert("INSERT INTO wishes (text, priority, added_at) VALUES (?, ?, ?)", (text, priority, added))


def test_wish_rules(st):
    day = date(2026, 12, 18)
    _wish(st, "How do volcanoes work?", "2026-12-18 03:00:00")  # added today (local) -> not yet
    assert picker.pick_wish(st, day) == (None, 1)
    old = _wish(st, "Why is the sky blue?", "2026-12-10 03:00:00")
    _wish(st, "What is a black hole?", "2026-12-12 03:00:00")
    w, after = picker.pick_wish(st, day)
    assert w.id == old and after == 2  # oldest first
    hi = _wish(st, "How do bees talk?", "2026-12-15 03:00:00", "high")
    assert picker.pick_wish(st, day)[0].id == hi  # high priority first
    # a wish used yesterday -> skip today (at most 1 per ~3 days) unless a high one waits
    eid = _edition(st, day - timedelta(days=1))
    st.run("UPDATE wishes SET status = 'used', used_in_edition = ? WHERE id = ?", (eid, hi))
    assert picker.pick_wish(st, day)[0] is None
    assert picker.pick_wish(st, day + timedelta(days=2))[0].id == old


def test_wish_placement():
    assert picker.wish_placement("Tell me the story of the Taj Mahal") == "story"
    assert picker.wish_placement("What is a KV cache really?") == "tech_word"
    assert picker.wish_placement("Why do cats purr?") == "feature"


# ---------------------------------------------------------------- puzzles
def _pw(w):
    return PuzzleWord(w, f"clue for {w[:2]}", f"meaning of {w[:2]}", f"I said {w} today.", f"Then {w} again.")


def test_build_puzzle_deterministic_and_valid():
    words = ["lumen", "quorum", "zenith", "pithy", "candor"]
    a = build_puzzle(_pw(words[0]), [_pw(w) for w in words[1:]], seed="2026-12-18")
    assert a == build_puzzle(_pw(words[0]), [_pw(w) for w in words[1:]], seed="2026-12-18")
    from readout.schema import Puzzle

    pz = Puzzle.model_validate(a)
    assert [w.word for w in pz.word_search] == words
    assert pz.quiz[1].type == "blank" and "____" in pz.quiz[1].q
    for s in pz.spot_the_wrong_word:
        assert uses_word(s.sentence, s.wrong) and not uses_word(s.sentence, s.fix)


# ---------------------------------------------------------------- LLM client
def _story(word):
    s = f"Today the word {word} made everyone smile."
    return " ".join([s] * 23)


class Fake:
    """Answers writer/clue prompts with valid JSON (or junk for the first `bad` calls)."""

    def __init__(self, bad=0, new_word="gossamer"):
        self.calls, self.bad, self.new_word = [], bad, new_word

    def __call__(self, body):
        self.calls.append(body)
        user = body["messages"][1]["content"]
        if len(self.calls) <= self.bad:
            return {"message": {"content": '{"headline": 1}'}, "prompt_eval_count": 10, "eval_count": 5}
        if "A reader taps a word" in user:
            words = re.findall(r"^- (.+)$", user.split("Words:\n", 1)[1], re.M)
            out = {"words": [{"word": w, "pos": "noun", "meaning": "what it means in the story"} for w in words]}
        elif "For each word below" in user:
            words = re.findall(r'^- "([^"]+)"', user, re.M)
            out = {"words": [{"word": w, "clue": "a short clue", "meaning": "plain meaning here",
                              "sentence_a": f"She used {w} well.", "sentence_b": f"We saw {w} at noon."} for w in words]}
        else:
            m = re.search(r'English word of the day: "([^"]+)"', user)
            word = m.group(1) if m else self.new_word
            out = {
                "headline": "A big day", "forecast": "Sunny with words",
                "word": {"word": word, "part_of_speech": "noun", "ipa": "/x/", "say_it": "x", "meaning": "a thing",
                         "hinglish_hint": "ek cheez", "examples": [f"One {word}.", f"Two {word}."],
                         "synonyms": [], "opposites": [], "sentence_prompt": "Write one!"},
                "tech": {"expansion": "full name", "one_liner": "it does a thing", "analogy": "like a shelf",
                         "interview_line": "it is fast", "steps": [{"label": f"S{i}", "caption": "c"} for i in range(3)],
                         "tokens": ["The", "cat", "sat", "down"], "facts": []},
                "interview": {"question": "Why?", "hint": "think", "model_answer": ["a", "b", "c"]},
                "story": {"title": "T", "text": _story(word), "speak": _story(word), "tricky_words": ["Smile"]},
                "comic": {"title": "C", "panels": [{"scene": "park", "lines": [{"who": "pixel", "text": f"Hi {word}"}],
                                                    "mood": {"pixel": "happy"}}] * 3},
                "flashback": {"authors": "A. Author", "paragraph": "It mattered.", "fun_fact": "True fact."},
                "asked": ({"title": "Answer", "paragraphs": ["one", "two"], "fun_fact": "f"}
                          if "asked: a reader asked" in user else None),
            }
        return {"message": {"content": json.dumps(out)}, "prompt_eval_count": 100, "eval_count": 50, "done_reason": "stop"}


def test_chat_json_cache_logging_and_length(st):
    fake = Fake()
    kw = dict(model="m", system="s", user="For each word below\n- \"lumen\"", schema=None, store=st,
              edition_date=date(2026, 12, 18), transport=fake)
    r1 = llm.chat_json(**kw)
    r2 = llm.chat_json(**kw)
    assert not r1.cached and r2.cached and len(fake.calls) == 1 and r1.content == r2.content
    assert fake.calls[0]["think"] is False and fake.calls[0]["options"]["temperature"] == 0.0
    u = llm.usage(st, date(2026, 12, 18))
    assert (u["calls"], u["cached"], u["prompt_tokens"], u["completion_tokens"]) == (2, 1, 100, 50)
    assert "Bearer" not in llm.LOG_FILE.read_text()
    with pytest.raises(llm.LLMError):
        llm.chat_json(**{**kw, "user": "other", "transport": lambda b: {"message": {"content": "{}"}, "done_reason": "length"}})


# ---------------------------------------------------------------- generator
def test_generate_full_edition_persists_everything(st):
    wordbank.import_bank(st, BANK, LOG)
    wid = _wish(st, "Why do cats purr?", "2026-12-10 03:00:00")
    fake = Fake()
    r = generator.generate(date(2026, 12, 18), store=st, transport=fake)
    ed = r.edition
    assert ed.kind == "regular" and r.model == "deepseek-v4.1-flash" and len(fake.calls) == 3  # writer, clues, glossary
    assert ed.read_aloud.glossary and all(g.meaning for g in ed.read_aloud.glossary.values())
    assert ed.word_wall.word == "quorum" and ed.word_wall.source == "lafzi"
    assert ed.asked and ed.asked.placement == "feature" and ed.curiosity.queued == 0
    assert ed.flashback.series_no == 1 and ed.tech_word.animation == "attention"  # P4: topic scene
    assert st.val("SELECT status FROM wishes WHERE id = ?", (wid,)) == "used"
    sections = {r["section"] for r in st.all("SELECT section FROM items")}
    assert {"word_wall", "puzzle", "flashback", "tech_word", "interview", "read_aloud", "comic"} <= sections
    assert json.loads(r.path.read_text())["date"] == "2026-12-18"
    with pytest.raises(generator.GenerationError):
        generator.generate(date(2026, 12, 18), store=st, transport=fake)
    r2 = generator.generate(date(2026, 12, 18), store=st, transport=fake, force=True)  # cached: no new calls
    assert len(fake.calls) == 3 and r2.edition.word_wall.word == "quorum"
    assert st.val("SELECT COUNT(*) FROM editions") == 1


def test_generate_retries_once_with_next_model(st):
    wordbank.import_bank(st, BANK, LOG)
    fake = Fake(bad=1)
    r = generator.generate(date(2026, 12, 18), store=st, transport=fake)
    assert r.edition.kind == "regular" and r.model == "kimi-k3"
    assert [c["model"] for c in fake.calls[:2]] == ["deepseek-v4.1-flash", "kimi-k3"]
    assert "rejected" in fake.calls[1]["messages"][1]["content"]


def test_generate_third_try_goes_back_to_first_model(st):
    wordbank.import_bank(st, BANK, LOG)
    fake = Fake(bad=2)
    r = generator.generate(date(2026, 12, 18), store=st, transport=fake)
    assert r.edition.kind == "regular" and r.model == "deepseek-v4.1-flash"
    assert [c["model"] for c in fake.calls[:3]] == ["deepseek-v4.1-flash", "kimi-k3", "deepseek-v4.1-flash"]


def test_generate_trims_overlong_lists_without_a_retry(st):
    wordbank.import_bank(st, BANK, LOG)
    fake = Fake()

    def chatty(body):
        r = fake(body)
        out = json.loads(r["message"]["content"])
        if "tech" in out:
            out["tech"]["facts"] = ["a", "b", "c", "d"]
            out["word"]["opposites"] = ["a", "b", "c", "d"]
            r["message"]["content"] = json.dumps(out)
        return r

    r = generator.generate(date(2026, 12, 18), store=st, transport=chatty)
    assert r.edition.kind == "regular" and len(fake.calls) == 3
    assert r.edition.tech_word.facts == ["a", "b", "c"] and r.edition.word_wall.opposites == ["a", "b", "c"]


def test_generate_falls_back_to_lite_and_keeps_wish(st, tmp_path):
    wordbank.import_bank(st, BANK, LOG)
    wid = _wish(st, "Why do cats purr?", "2026-12-10 03:00:00")
    fake = Fake(bad=99)
    r = generator.generate(date(2026, 12, 18), store=st, transport=fake)
    ed = r.edition
    assert ed.kind == "lite" and r.model is None and len(fake.calls) == 3  # first try + two retries
    assert ed.tech_word is None and ed.read_aloud is None and ed.comic is None
    assert ed.curiosity.queued == 1 and st.val("SELECT status FROM wishes WHERE id = ?", (wid,)) == "queued"
    html = render.render_edition(ed, tmp_path).read_text()
    assert 'id="tech"' not in html and 'id="puzzles"' in html and 'id="flashback"' in html


def test_generate_new_word_when_nothing_due(st):
    fake = Fake(new_word="gossamer")
    st.run("INSERT INTO words (word, meaning, due_date) VALUES ('lumen', 'light', '2027-01-30')")
    for w in ("quorum", "zenith", "pithy", "candor"):
        st.run("INSERT INTO words (word, meaning, due_date) VALUES (?, 'm', '2027-02-01')", (w,))
    r = generator.generate(date(2026, 12, 18), store=st, transport=fake)
    assert r.edition.word_wall.word == "gossamer" and r.edition.word_wall.source == "new"
    row = st.one("SELECT source, due_date FROM words WHERE word = 'gossamer'")
    assert row["source"] == "new" and str(row["due_date"]) == "2026-12-19"


def test_generated_edition_renders(st, tmp_path):
    wordbank.import_bank(st, BANK, LOG)
    r = generator.generate(date(2026, 12, 18), store=st, transport=Fake())
    html = render.render_edition(r.edition, tmp_path).read_text()
    for sec in ("word", "tech", "interview", "read", "puzzles", "comic", "flashback", "asked" if r.edition.asked else "wish"):
        assert f'id="{sec}"' in html
    assert 'id="steps"' in html and "googleapis" not in html and "gstatic" not in html


# ---------------------------------------------------------------- API + auth
@pytest.fixture
def client(monkeypatch):
    from fastapi.testclient import TestClient

    from readout import app as appmod

    saved = []
    monkeypatch.setattr(appmod, "save_wish", lambda text, prio: saved.append((text, prio)) or len(saved))
    monkeypatch.setattr(appmod, "limiter", appmod.RateLimiter())
    from conftest import AUTH

    c = TestClient(appmod.app, headers=AUTH)
    c.saved = saved
    return c


def test_api_wish_validates_and_saves(client):
    r = client.post("/api/wish", json={"text": "  How do   volcanoes work? ", "priority": "high"})
    assert r.status_code == 201 and r.json() == {"ok": True, "queued": 1}
    assert client.saved == [("How do volcanoes work?", "high")]
    assert client.post("/api/wish", json={"text": "hi"}).status_code == 400
    assert client.post("/api/wish", json={"text": "x" * 281}).status_code == 400
    assert client.post("/api/wish", json={"text": "fine wish", "priority": "urgent"}).status_code == 400
    assert client.post("/api/wish", content=b"x" * 5000, headers={"content-type": "application/json"}).status_code == 413
    r = client.post("/api/wish", data={"text": "form wish works", "priority": "normal"})
    assert r.status_code == 201 and len(client.saved) == 2


def test_api_wish_rate_limit_per_client(client):
    h = {"cf-connecting-ip": "203.0.113.9"}
    codes = [client.post("/api/wish", json={"text": f"wish number {i}"}, headers=h).status_code for i in range(6)]
    assert codes == [201] * 5 + [429]
    assert client.post("/api/wish", json={"text": "other client"}, headers={"cf-connecting-ip": "198.51.100.1"}).status_code == 201


def test_rate_limiter_window_expires():
    from readout.app import RateLimiter

    now = [0.0]
    rl = RateLimiter(((2, 10),), clock=lambda: now[0])
    assert rl.allow("a") and rl.allow("a") and not rl.allow("a")
    now[0] = 11
    assert rl.allow("a")


def test_auth_plumbing(monkeypatch):
    assert auth.check_token("abc", "abc") and not auth.check_token("abd", "abc")
    assert not auth.check_token(None, "abc") and not auth.check_token("abc", "")
    assert auth.token_hash("abc") == auth.token_hash("abc") != auth.token_hash("abd")
    assert auth.enforced() is True  # P3: enforced
    auth.clear_caches()
    monkeypatch.setenv("READOUT_EDITION_TOKEN", "t0k3n")
    try:
        assert auth.edition_token() == "t0k3n" and auth.check_token("t0k3n")
    finally:
        auth.clear_caches()


# ---------------------------------------------------------------- fonts
def test_fonts_self_hosted(tmp_path):
    from pathlib import Path

    for f in Path(render.TEMPLATES).glob("*.j2"):
        assert "googleapis" not in f.read_text() and "gstatic" not in f.read_text()
    css = (render.STATIC / "css" / "fonts.css").read_text()
    for url in re.findall(r"url\(([^)]+)\)", css):
        assert not url.startswith("http") and (render.STATIC / "css" / url).resolve().is_file()
