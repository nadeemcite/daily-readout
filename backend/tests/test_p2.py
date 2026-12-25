"""P2: word bank import + SR, puzzles, LLM client, auth, fonts.
All fixtures are synthetic (the real word bank is personal and lives only in the DB)."""

from __future__ import annotations

import json
import re
from datetime import date

import pytest

from readout import ROOT, auth, llm, papers, wordbank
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
def _edition(st, day, **items):
    eid = st.insert("INSERT INTO editions (edition_date, edition_no, content) VALUES (?, ?, '{}')",
                    (day.isoformat(), int(st.val("SELECT COUNT(*) FROM editions")) + 1))
    for section, payload in items.items():
        st.run("INSERT INTO items (edition_id, section, kind, payload) VALUES (?, ?, 'x', ?)",
               (eid, section, json.dumps(payload)))
    return eid


def test_papers_parse_numbers_from_folders():
    readme = "| 001 | 2013 | [Word2Vec](001_word2vec/) |\n| 002 | 2014 | [GloVe](002_glove/) |"
    ps = papers.parse(["002_glove", "001_word2vec"], readme)
    assert [(p.no, p.title, p.year) for p in ps] == [(1, "Word2Vec", 2013), (2, "GloVe", 2014)]
    with pytest.raises(ValueError):
        papers.parse(["001_word2vec", "003_x"], readme)


def _wish(st, text, added, priority="normal"):
    return st.insert("INSERT INTO wishes (text, priority, added_at) VALUES (?, ?, ?)", (text, priority, added))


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
class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, body):
        self.calls.append(body)
        return {"message": {"content": '{"words": []}'}, "prompt_eval_count": 100, "eval_count": 50, "done_reason": "stop"}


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
# ---------------------------------------------------------------- API + auth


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
def test_fonts_self_hosted():
    from pathlib import Path

    static = Path(ROOT) / "static"
    css = (static / "css" / "fonts.css").read_text()
    for url in re.findall(r"url\(([^)]+)\)", css):
        assert not url.startswith("http") and (static / "css" / url).resolve().is_file()
