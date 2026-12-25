"""Replan stage 2: category modules, nightly runner, spares, help, evals gate. No real model is called."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

from types import SimpleNamespace

import pytest

from readout import daily, llm, modelcall
from readout.categories import CATEGORIES, DEFAULTS, LANGS, evals, run, WRITTEN
from readout.categories.base import check_language
from readout.categories.story import Help as StoryHelp
from readout.categories.vocabulary import Help as VocabHelp
from readout.store import Store

DAY = date(2026, 12, 25)
GOOD = {"problems": [], "accuracy": 5, "level": 5, "fun": 4}
TEXT = " ".join(["Mina found a small brass key under the old wooden chair."] * 13)
HELP_TEXT = {"hinglish": "yeh bahut aasan matlab hai", "hindi": "यह बहुत आसान मतलब है", "thai": "นี่คือความหมายที่ง่ายมาก"}


class Models:
    """Stands in for the provider. `bad`: purposes whose output is rubbish. `verdicts`: editor replies, in order."""

    def __init__(self, bad=(), verdicts=()):
        self.bad, self.verdicts, self.calls, self.prompts = set(bad), list(verdicts), [], []

    def __call__(self, body):
        user = body["messages"][1]["content"]
        kind, out = self._reply(user, body["messages"][0]["content"])
        self.calls.append(kind)
        self.prompts.append((kind, user))
        return {"message": {"content": json.dumps({} if kind in self.bad else out)}}

    def _reply(self, user, system):
        if "editor who reviews" in system:
            return "editor", self.verdicts.pop(0) if self.verdicts else GOOD
        if "whether a learning app" in system or "decide whether" in system:
            return "screen", {"ok": "BADWORD" not in user, "reason": "r"}
        if "learning English by explaining" in system:
            lang = next(k for k, v in LANGS.items() if v in user)
            t = HELP_TEXT[lang]
            if user.startswith("Idiom:"):
                return "help", {"meaning": t, "examples": [t, t]}
            if user.startswith("Conversation:"):
                words = re.search(r"your language in the same moment \(at most 12 words\): (.*?)\.\n", user).group(1).split("; ")
                return "help", {"gist": t, "phrases": [{"word": w, "meaning": t} for w in words]}
            if user.startswith("Wrong:"):
                return "help", {"rule": t, "trick": t}
            if user.startswith("Fact:"):
                return "help", {"gist": t}
            if user.startswith("Tech term:"):
                return "help", {"meaning": t, "analogy": t}
            if user.startswith("Interview question:"):
                return "help", {"question": t, "hint": t}
            if user.startswith("Paper:"):
                return "help", {"gist": t}
            if user.startswith("Question:"):
                return "help", {"answer": t}
            if user.startswith("Word:"):
                return "help", {"meaning": t, "hint": t, "examples": [t, t]}
            if user.startswith("Story:"):
                words = re.search(r"at most 8 words\): (.*?)\.", user).group(1).split(", ")
                return "help", {"gist": t, "tricky_words": [{"word": w, "meaning": t} for w in words]}
            if user.startswith("words ="):
                return "help", {"words": [{"word": w, "meaning": t} for w in re.findall(r"^- (\w+):", user, re.M)]}
            return "help", {"joke": t + "!" * len(self.calls)}
        if user.startswith("Teach the English word"):
            w = re.search(r'word "(\w+)"', user).group(1)
            return "vocabulary", {"word": w, "part_of_speech": "adjective", "ipa": "/x/", "say_it": "X", "meaning": "a thing",
                                  "examples": [f"This is {w} here.", f"That was {w} again."], "synonyms": ["a"] * 6,
                                  "opposites": [], "sentence_prompt": "Your turn?", "illustration": "unknown"}
        if user.startswith("Write a short story"):
            return "story", {"plan": "p", "title": f"Key {len(self.calls)}", "text": TEXT,
                             "tricky_words": ["Brass", "wooden", "key", "elephant"]}
        if user.startswith("Write clues"):
            words = re.search(r"in the list could: (.*?)\.", user).group(1).split(", ")
            return "puzzles", {"words": [{"word": w, "clue": "guess me", "meaning": f"meaning {i}",
                                          "sentence_a": f"We saw {w} today.", "sentence_b": f"They said {w} twice."}
                                         for i, w in enumerate(words)]}
        if user.startswith("Word of the day"):
            w = re.search(r'day: "(\w+)"', user).group(1)
            panel = {"scene": "park", "lines": [{"who": "pixel", "text": f"So {w}!"}]}
            return "comic", {"plan": "p", "title": f"Joke {len(self.calls)}", "panels": [panel] * 3}
        q = {"q": "Why?", "right": "to go faster", "wrong": ["to go slower", "to sing"], "why": "It saves work."}
        if user.startswith("Teach the English idiom"):
            return "idiom", {"meaning": "m", "sounds_like": "s", "when": "w", "examples": ["One.", "Two."], "questions": [q, q]}
        if user.startswith("Write a short everyday conversation"):
            return "conversation", {"title": "T", "a": "Guest", "b": "Host", "phrases": [{"phrase": p, "meaning": "m"} for p in
                                    ("no problem", "I’d love to", "see you then", "one too many")],
                                    "lines": [{"who": "ab"[i % 2], "text": x} for i, x in enumerate(
                                        ("Come at six?", "I'd love to!", "Bring a friend.", "Sure, no problem.", "Great.", "See you then!"))],
                                    "questions": [q, q]}
        if user.startswith("Teach a common mistake"):
            return "mistake", {"rule": "r", "trick": "t", "examples": ["One.", "Two."], "questions": [q, q, q]}
        if user.startswith("Explain this curious fact"):
            return "curious_fact", {"title": "T", "text": " ".join(["easy"] * 60), "try_this": "Look up?"}
        if user.startswith("Explain the tech term"):
            return "tech_word", {"expansion": "a thing", "one_liner": "It is a thing.", "analogy": "Like a shelf.",
                                 "in_a_sentence": "We use it.", "labels": ["one", "two", "three", "four"],
                                 "steps": [{"label": "Start", "caption": "It starts."}] * 6, "questions": [q, q]}
        if user.startswith("Write one AI engineer"):
            return "interview", {"question": "A bot is slow. What do you check first?", "difficulty": "easy", "hint": "Measure it.",
                                 "model_answer": ["Measure where the time goes first.", "SECRET cache the repeated work.",
                                                  "Use a smaller model for easy calls."]}
        if user.startswith("Tell the story of this"):
            return "research_paper", {k: " ".join(["easy"] * 30) for k in ("problem", "idea", "impact")} | {"fun_fact": "True."}
        if user.startswith("A reader asked this"):
            return "you_asked", {"title": "Salt!", "paragraphs": [" ".join(["salt"] * 35)] * 2, "fun_fact": None}
        assert user.startswith("A reader taps a word")
        words = re.findall(r"^- (.+)$", user, re.M)
        return "glossary", {"words": [{"word": w, "pos": "noun", "meaning": "something here"} for w in words]}


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(llm, "LOG_FILE", tmp_path / "llm.jsonl")
    monkeypatch.setattr(modelcall, "BUSY_WAIT_S", 0)
    monkeypatch.setattr(evals, "approved", lambda cat, models, lang=None: models)
    s = Store.open(f"sqlite:///{tmp_path / 'c.sqlite3'}")
    yield s
    s.close()


def _user(st, email, lang=None, categories=()):
    uid = st.insert("INSERT INTO users (email, help_lang) VALUES (?, ?)", (email, lang))
    for c in categories:
        st.run("INSERT INTO user_categories (user_id, category) VALUES (?, ?)", (uid, c))
    st.commit()
    return uid


def _gen(st, day=DAY, models=None, **kw):
    return run.generate(st, day, transport=models or Models(), audio=False, **{"spares": False, **kw})


# ---------------------------------------------------------------- the nightly run
def test_generates_the_four_defaults_once(st):
    m = Models()
    out = _gen(st, models=m)
    assert set(out) == set(DEFAULTS) and all(r["ok"] for r in out.values()), out
    assert st.val("SELECT COUNT(*) FROM daily_content") == 4 and "help" not in m.calls  # nobody needs help text
    n = len(m.calls)
    assert all(r["result"] == "exists" for r in _gen(st, models=m).values()) and len(m.calls) == n
    word = run.load(st, DAY, "vocabulary")[1]
    assert word.word in run.word_list() and len(word.synonyms) == 4 and word.illustration != "unknown"
    story = run.load(st, DAY, "story")[1]
    assert story.tricky_words == ["brass", "wooden", "key"] and story.glossary["brass"].meaning
    assert run.load(st, DAY, "comic")[1].word == word.word == run.load(st, DAY, "puzzles")[1].words[0].word.lower()


def test_only_what_users_have_on_and_only_their_languages(st):
    st.run("DELETE FROM users")
    _user(st, "a@example.com", "thai", ["vocabulary"])
    _user(st, "b@example.com", "hindi", ["comic"])
    _user(st, "c@example.com", "none", ["vocabulary"])
    out = _gen(st)
    assert set(out) == {"vocabulary", "comic"}
    rows = st.all("SELECT c.category, h.lang FROM content_help h JOIN daily_content c ON c.id = h.content_id")
    assert {(r["category"], r["lang"]) for r in rows} == {("vocabulary", "thai"), ("comic", "hindi")}
    # a new language the same day adds only the missing help
    _user(st, "d@example.com", "hinglish", ["comic"])
    m = Models()
    _gen(st, models=m)
    assert m.calls == ["help", "editor"]


def test_one_failing_category_does_not_touch_the_others(st):
    out = _gen(st, models=Models(bad={"story"}))
    assert not out["story"]["ok"] and "MISSING" in out["story"]["result"]
    assert all(out[k]["ok"] for k in ("vocabulary", "puzzles", "comic"))
    assert _gen(st)["story"]["ok"]  # the catch-up run fills the hole


def test_spare_goes_out_when_the_models_fail(st):
    _gen(st, spares=True)
    spare = st.one("SELECT topic FROM content_spares WHERE category = 'vocabulary'")["topic"]
    assert spare != run.load(st, DAY, "vocabulary")[1].word
    nxt = DAY + timedelta(days=1)
    assert run.pick(st, nxt, "vocabulary").word != spare  # held back for a bad night
    out = _gen(st, nxt, Models(bad={"vocabulary", "story"}))
    assert out["vocabulary"]["ok"] and out["vocabulary"]["result"].startswith("spare")
    assert out["story"]["result"].startswith("spare")
    assert run.load(st, nxt, "vocabulary")[1].word == spare == run.load(st, nxt, "comic")[1].word
    assert st.val("SELECT COUNT(*) FROM content_spares WHERE category = 'vocabulary'") == 0


def test_spares_stop_at_the_configured_number(st):
    for i in range(4):
        _gen(st, DAY + timedelta(days=i), spares=True)
    assert {r["n"] for r in st.all("SELECT COUNT(*) AS n FROM content_spares GROUP BY category")} == {2}


def test_words_and_themes_do_not_repeat(st):
    words, themes = [], []
    for i in range(12):
        c = run.pick(st, DAY + timedelta(days=i), "story")
        words.append(c.word)
        themes.append(c.theme)
        for cat, topic in (("vocabulary", c.word), ("story", c.theme)):
            st.run("INSERT INTO content_history (day, category, topic, title) VALUES (?, ?, ?, 'T')",
                   (c.day.isoformat(), cat, topic))
    assert len(set(words)) == len(set(themes)) == 12
    c = run.pick(st, DAY + timedelta(days=12), "puzzles")
    assert len(set(c.words)) == 5 and set(c.words[1:]) == set(words[-4:])  # puzzles practise the last days' words


def test_word_never_comes_from_a_private_list(st):
    uid = st.val("SELECT id FROM users WHERE is_owner = 1")
    st.run("INSERT INTO words (word, meaning, due_date, source, user_id) VALUES ('zyzzyva', 'a beetle', '2026-12-01', 'lafzi', ?)", (uid,))
    assert run.pick(st, DAY, "vocabulary").word in run.word_list() and "zyzzyva" not in run.word_list()


def test_word_list_is_clean():
    raw = run.WORDS_FILE.read_text().split()
    assert len(raw) == len(set(raw)) > 365 and all(re.fullmatch(r"[a-z]{3,14}", w) for w in raw)


# ---------------------------------------------------------------- the editor
def test_editor_notes_go_into_the_next_draft_and_the_best_one_wins(st):
    ok = {**GOOD, "accuracy": 4}
    m = Models(verdicts=[{**GOOD, "accuracy": 2, "problems": ["the key vanishes"]}, {**ok, "fun": 5}, ok, ok])
    cat = CATEGORIES["story"]
    content, _ = run.write(cat, cat.cases[0], ["m"], transport=m)
    drafts = [p for k, p in m.prompts if k == "story"]
    assert len(drafts) == 4 and "the key vanishes" not in drafts[0] and "the key vanishes" in drafts[1]
    assert content.title == "Key 2"  # the second draft scored highest


def test_editor_rejecting_everything_is_a_failure(st):
    cat = CATEGORIES["comic"]
    with pytest.raises(modelcall.GenerationError, match="editor rejected"):
        run.write(cat, cat.cases[0], ["m"], transport=Models(verdicts=[{**GOOD, "accuracy": 1}] * 4))


def test_missing_editor_does_not_cost_the_day(st):
    cat = CATEGORIES["vocabulary"]
    a = modelcall.Attempts()
    content, _ = run.write(cat, cat.cases[0], ["m"], transport=Models(bad={"editor"}), attempts=a)
    assert content.word == cat.cases[0].word and any("no editor review" in x for x in a.log)


# ---------------------------------------------------------------- help
def test_help_must_be_in_the_right_language():
    def h(t):
        return VocabHelp(meaning=t, hint=t, examples=[t, t])

    check_language(h("'look forward to' के बाद 'meeting' आता है, 'meet' नहीं"), "hindi")  # quoted English is fine
    with pytest.raises(ValueError):
        check_language(h("'I agree with you.'"), "hindi")  # but not on its own

    for lang, text in HELP_TEXT.items():
        check_language(h(text), lang)
    check_language(h("Bilkul bheega hua, poora geela"), "hinglish")  # Hindi without any of the usual small words
    for lang, text in (("thai", HELP_TEXT["hindi"]), ("hindi", "this is plain English"), ("hinglish", HELP_TEXT["hindi"]),
                       ("hinglish", "this is plain English only")):
        with pytest.raises(ValueError):
            check_language(h(text), lang)


def test_help_must_cover_the_same_words():
    cat = CATEGORIES["story"]
    c = cat.content(title="t", text="a", speak="a", tricky_words=["brass", "key"])
    with pytest.raises(ValueError, match="exactly"):
        cat.check_help(c, StoryHelp(gist="x", tricky_words=[{"word": "key", "meaning": "x"}]))


# ---------------------------------------------------------------- evals
@pytest.mark.parametrize("key", CATEGORIES)
def test_eval_needs_good_scores_and_a_judge_that_catches_a_bad_copy(st, key, tmp_path, monkeypatch):
    cat = CATEGORIES[key]

    class Judged(Models):
        def _reply(self, user, system):
            if "editor who reviews" in system and self.spoiled in user:
                return "editor", {**GOOD, "accuracy": 1}
            return super()._reply(user, system)

    m = Judged()
    good = run.write(cat, cat.cases[0], ["m"], transport=Models())[0]
    m.spoiled = cat.review_view(cat.spoil(good))
    assert m.spoiled != cat.review_view(good)
    if key in ("vocabulary", "puzzles"):  # the fake writes the same thing every time, so the spoiled copy is known
        rep = evals.run_content(cat, "m", transport=m)
        assert rep.passed and len(rep.cases) == len(cat.cases) == 5
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "fresh")
    assert not evals.run_content(cat, "m", transport=Models()).passed  # a judge that likes everything proves nothing


def test_only_approved_models_are_used(tmp_path, monkeypatch):
    monkeypatch.setattr(evals, "APPROVED", tmp_path / "approved.json")
    cat = CATEGORIES["comic"]
    assert evals.approved(cat, ["m"]) == []
    evals.approve(cat, evals.Report("comic", "m"))
    assert evals.approved(cat, ["other", "m"]) == ["m"] and evals.approved(cat, ["m"], "thai") == []
    monkeypatch.setattr(type(cat), "judge", "something else")  # any change to the prompt or bar needs new evals
    assert evals.approved(cat, ["m"]) == []


@pytest.mark.parametrize("key", WRITTEN)
def test_the_live_setup_has_passed_its_evals(key):
    """Fails when a prompt, setting or model changed without `readout categories evals --approve`."""
    cat = WRITTEN[key]
    assert evals.approved(cat, run.settings(key)["models"])
    for lang in LANGS:
        assert evals.approved(cat, run.settings("help")["models"][lang], lang), lang


def test_judge_is_never_the_writer_or_the_editor():
    judge = set(run.settings("judge")["models"])
    used = set(run.settings("editor")["models"])
    for k in CATEGORIES:
        used |= set(run.settings(k)["models"])
    for models in run.settings("help")["models"].values():
        used |= set(models)
    assert not judge & used


# ---------------------------------------------------------------- wiring
def test_daily_job_reports_categories(st, monkeypatch):
    from readout import alerts

    alerts.set_armed(True)
    monkeypatch.setattr(run, "generate", lambda *a, **k: {"story": {"ok": True, "result": "spare", "notes": []},
                                                          "comic": {"ok": False, "result": "MISSING", "notes": ["n"]}})
    r = daily.run(day=DAY, store=st)
    assert not r.ok and r.steps["story"] == "spare" and "comic: n" in r.notes
    assert {(a["source"], a["level"]) for a in alerts.read_alerts()} == {("story", "warning"), ("comic", "error")}


def test_deleting_content_takes_help_and_answers_but_not_history(st):
    st.run("UPDATE users SET help_lang = 'thai'")
    _gen(st)
    cid = run.load(st, DAY, "vocabulary")[0]
    st.run("INSERT INTO content_answers (user_id, content_id, part, answer) VALUES ((SELECT MIN(id) FROM users), ?, 'sentence', '{}')", (cid,))
    st.run("DELETE FROM daily_content")
    assert st.val("SELECT COUNT(*) FROM content_help") == st.val("SELECT COUNT(*) FROM content_answers") == 0
    assert st.val("SELECT COUNT(*) FROM content_history") == 4


def test_vocabulary_help_may_not_leave_the_word_in_its_examples():
    cat = CATEGORIES["vocabulary"]
    content = SimpleNamespace(word="mend")
    ok = {"meaning": "m", "hint": "h", "examples": ["shirt theek karo", "kursi theek karo"]}
    cat.check_help(content, cat.help(**ok))
    with pytest.raises(ValueError, match="mend"):
        cat.check_help(content, cat.help(**{**ok, "examples": ["shirt mend karo", "kursi theek karo"]}))


def test_help_goes_through_the_editor_too(st):
    bad = {"problems": ["wrong meaning"], "accuracy": 2, "level": 5, "fun": 4}
    cat = CATEGORIES["comic"]
    _gen(st)
    content = run.load(st, DAY, "comic")[1]
    m = Models(verdicts=[bad, GOOD])
    run.write_help(cat, content, "thai", ["m"], day=DAY, transport=m)
    assert m.calls == ["help", "editor", "help", "editor"] and "wrong meaning" in m.prompts[2][1]
    with pytest.raises(modelcall.GenerationError, match="editor rejected"):
        run.write_help(cat, content, "hindi", ["m"], day=DAY, transport=Models(verdicts=[bad] * 9))
