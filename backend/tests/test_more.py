"""Stages 4 and 5: the categories a reader can add, and the Curiosity Inbox. No real model is called."""

import json
from datetime import timedelta

import pytest
from test_categories import Models
from test_home import A, B, DAY, answer, as_user, card, env, home  # noqa: F401 - env is a fixture

from readout import cleanup, daily, inbox, llm, users
from readout.categories import CATEGORIES, DEFAULTS, WRITTEN, evals, run
from readout.categories.tech_word import animation_for

ALL = list(CATEGORIES)
SUBJECTS = (("tech_word", "term"), ("interview", "angle"), ("research_paper", "paper"), ("idiom", "idiom"),
            ("conversation", "situation"), ("mistake", "pair"), ("curious_fact", "fact"))


@pytest.fixture
def full(env):  # noqa: F811
    env.patch("/api/me", json={"categories": ALL, "help_lang": "thai"})
    run.generate(env.st, DAY, audio=False, spares=False)
    return env


def ask(c, text):
    return c.post("/api/ask", json={"text": text})


# ---------------------------------------------------------------- the three categories
def test_new_categories_are_off_until_chosen(env):  # noqa: F811
    assert set(DEFAULTS) == {"vocabulary", "story", "puzzles", "comic"}
    assert env.st.val("SELECT COUNT(*) FROM daily_content") == 4
    me = env.get("/api/me").json()["categories"]
    assert [c["key"] for c in me if not c["on"]] == [k for k in ALL if k not in DEFAULTS]
    assert len(ALL) == 11
    env.patch("/api/me", json={"categories": ALL})
    assert card(env, "tech_word")["id"] is None and home(env)["score"]["max"] == 30  # not made yet: not counted
    out = run.generate(env.st, DAY, audio=False, spares=False)
    assert all(r["ok"] for r in out.values()) and home(env)["score"]["max"] == 80


def test_tech_word(full):
    c = card(full, "tech_word")
    t = c["content"]
    assert t["term"] == "Self-Attention" and t["animation"] == "attention" and len(t["steps"]) == 5 and len(t["labels"]) == 4
    assert c["help"]["analogy"] and set(c["media"]["say"]) == {"techTerm", "techLine"}
    q = t["quiz"]
    assert all(x["options"][x["answer"]] == "to go faster" for x in q)
    j = answer(full, "tech_word", "quiz", {"picks": {"0": q[0]["answer"]}}).json()
    assert j["score"] == 5 and j["streak"]["today"]
    assert answer(full, "tech_word", "quiz", {"picks": {"1": (q[1]["answer"] + 1) % 3}}).json()["score"] == 5
    assert animation_for("KV Cache") == "kv_cache" and animation_for("Chain of Thought") == "steps"


def test_interview_hides_its_answer_until_the_reader_has_answered(full):
    c = card(full, "interview")
    assert "SECRET" not in json.dumps(c) and "angle" not in c["content"]
    assert answer(full, "interview", "answer", {"text": "too short"}).status_code == 400
    j = answer(full, "interview", "answer", {"text": "I would first measure where the time goes and then fix the slowest part. " * 2}).json()
    assert j["score"] == 8 and j["feedback"]["stars"] == 4 and "SECRET" in j["feedback"]["model_answer"][1]
    n = len(full.models.calls)
    again = answer(full, "interview", "answer", {"text": "another long answer after reading the model answer " * 4}).json()
    assert again["score"] == 8 and again["answer"] == j["answer"] and len(full.models.calls) == n  # one try


def test_a_rough_interview_grade_can_be_marked_again(full):
    full.models.bad = {"grade"}
    text = "I would measure the slow part first and then I would fix it with a cache because it repeats."
    j = answer(full, "interview", "answer", {"text": text}).json()
    assert j["grader"] == "rules" and j["score"] == 4
    full.models.bad = set()
    j = answer(full, "interview", "answer", {}).json()
    assert j["score"] == 8 and j["answer"]["text"] == text and card(full, "interview")["answers"]["answer"]["grader"] != "rules"


def test_research_paper_has_no_score(full):
    c = card(full, "research_paper")
    assert c["content"]["no"] == 1 and c["content"]["link"].startswith("https://github.com/") and c["help"]["gist"]
    assert not c["scored"] and "research_paper" not in home(full)["score"]["categories"]


def test_subjects_do_not_repeat_and_spares_take_others(full):
    st = full.st
    seen = {k: {run.load(st, DAY, k)[1].model_dump()[f]} for k, f in
            SUBJECTS}
    run.generate(st, DAY + timedelta(days=1), audio=False, spares=True)
    for k, f in SUBJECTS:
        new = run.load(st, DAY + timedelta(days=1), k)[1].model_dump()[f]
        spare = st.val("SELECT topic FROM content_spares WHERE category = ?", (k,))
        assert new not in seen[k] and spare not in seen[k] | {new}


def test_a_spare_keeps_its_subject(full):
    st, nxt = full.st, DAY + timedelta(days=1)
    run.generate(st, DAY, audio=False, spares=True)
    spare = st.val("SELECT topic FROM content_spares WHERE category = 'interview'")
    out = run.generate(st, nxt, audio=False, spares=False, transport=Models(bad={"interview"}))
    assert out["interview"]["result"].startswith("spare")
    assert st.val("SELECT topic FROM content_history WHERE category = 'interview' AND day = ?", (nxt.isoformat(),)) == spare


def test_old_edition_topics_are_remembered_at_once(env):  # noqa: F811
    ed = {"tech_word": {"term": "Self-Attention"}, "flashback": {"paper": CATEGORIES["research_paper"].subjects()[0]}}
    env.st.run("INSERT INTO editions (edition_date, edition_no, content) VALUES ('2026-12-20', 3, ?)", (json.dumps(ed),))
    env.st.commit()
    cleanup.run(env.st, DAY)
    assert env.st.val("SELECT COUNT(*) FROM editions") == 1  # still inside the 14 days
    assert run.pick(env.st, DAY, "tech_word").subject == "Embedding"
    assert run.pick(env.st, DAY, "research_paper").subject == CATEGORIES["research_paper"].subjects()[1]


@pytest.mark.parametrize("key", [*(k for k, _ in SUBJECTS), "you_asked"])
def test_new_writers_have_what_evals_need(key):
    cat = WRITTEN[key]
    assert len(cat.cases) == 5 and len({c.subject for c in cat.cases}) == 5
    content, _ = run.write(cat, cat.cases[0], ["m"], transport=Models())
    assert cat.spoil(content) != content and cat.review_view(content) and evals.fingerprint(cat) != evals.fingerprint(cat, "thai")
    if key != "you_asked":
        assert set(c.subject for c in cat.cases) <= set(cat.subjects())


# ---------------------------------------------------------------- Curiosity Inbox
def test_ask_wait_and_take_back(env):  # noqa: F811
    a, b = as_user(A), as_user(B)
    for bad in ("hi", "x" * 281, "    "):
        assert ask(a, bad).status_code == 400
    for i in range(4):
        r = ask(a, f"How does thing {i} work?")
        assert r.status_code == 200
    assert r.json()["left"] == 0 and ask(a, "One more question?").status_code == 400
    assert home(b)["asked"] == {"answer": None, "waiting": [], "left": 4}
    first = home(a)["asked"]["waiting"][0]
    b.post("/api/ask", json={"remove": first["id"]})  # somebody else's question
    assert len(home(a)["asked"]["waiting"]) == 4
    assert len(a.post("/api/ask", json={"remove": first["id"]}).json()["waiting"]) == 3
    assert ask(a, "how does THING 1 work?").status_code == 400  # already waiting
    assert a.post("/api/ask", json={"remove": "x"}).status_code == 400


def test_one_private_answer_a_night_in_the_askers_language(env):  # noqa: F811
    a, b, st = as_user(A), as_user(B), env.st
    a.patch("/api/me", json={"help_lang": "thai"})
    for t in ("Why is the sea salty?", "How do planes fly?"):
        ask(a, t)
    ask(b, "Why do cats purr?")
    r = inbox.answer_all(st, DAY)
    assert (r["asked"], r["answered"], r["failed"]) == (2, 2, 0), r
    x = home(a)["asked"]
    assert x["answer"]["question"] == "Why is the sea salty?" and x["answer"]["content"]["title"] and x["answer"]["help"]["answer"]
    assert [q["text"] for q in x["waiting"]] == ["How do planes fly?"]
    assert home(b)["asked"]["answer"]["question"] == "Why do cats purr?" and home(b)["asked"]["answer"]["help"] is None
    assert home(env)["asked"]["answer"] is None and home(a)["streak"]["current"] == 0  # a bonus: no streak, no score
    assert inbox.answer_all(st, DAY)["asked"] == 0  # one a night, also when the job runs twice
    assert inbox.answer_all(st, DAY + timedelta(days=1))["answered"] == 1


def test_unfit_questions_are_declined_and_failures_wait(env):  # noqa: F811
    a, st = as_user(A), env.st
    ask(a, "BADWORD something harmful")
    assert inbox.answer_all(st, DAY)["declined"] == 1
    assert home(a)["asked"]["answer"] == {"question": "BADWORD something harmful", "content": None, "help": None}
    ask(a, "How do planes fly?")
    for n in range(1, 4):
        r = inbox.answer_all(st, DAY + timedelta(days=n), transport=Models(bad={"you_asked"}))
        assert r["failed"] == 1 and "planes" not in " ".join(r["notes"])
        assert len(home(a)["asked"]["waiting"]) == (1 if n < 3 else 0)  # after three nights it stops waiting


def test_nightly_job_answers_and_cleanup_forgets(env, monkeypatch):  # noqa: F811
    from readout import alerts

    alerts.set_armed(True)
    ask(as_user(A), "How do planes fly?")
    monkeypatch.setattr(run, "generate", lambda *a, **k: {})
    r = daily.run(day=DAY, store=env.st, audio=False)
    assert r.ok and r.steps["questions"] == "1 answered, 0 declined, 0 failed"
    ask(as_user(A), "Why is the sky blue?")
    env.st.run("INSERT INTO daily_content (day, category, content) SELECT ?, category, content FROM daily_content WHERE category = 'comic'",
               ((DAY + timedelta(days=20)).isoformat(),))
    cleanup.run(env.st, DAY + timedelta(days=20))
    assert [q["text"] for q in env.st.all("SELECT text FROM questions")] == ["Why is the sky blue?"]
    assert users.owner_id(env.st) and llm.LOG_FILE


# ---------------------------------------------------------------- stage 5: idiom, conversation, mistake, curious fact
@pytest.mark.parametrize(("key", "n"), [("idiom", 2), ("conversation", 2), ("mistake", 3)])
def test_quiz_lessons_are_marked_by_code(full, key, n):
    c = card(full, key)
    quiz, calls = c["content"]["quiz"], len(full.models.calls)
    assert len(quiz) == n and all(q["options"][q["answer"]] == "to go faster" for q in quiz) and c["help"]
    j = answer(full, key, "quiz", {"picks": {"0": quiz[0]["answer"]}}).json()
    assert j["score"] == round(10 / n, 1) and j["streak"]["today"]
    j = answer(full, key, "quiz", {"picks": {str(i): q["answer"] for i, q in enumerate(quiz)}}).json()
    assert j["score"] == 10 and len(full.models.calls) == calls  # no model needed


def test_curious_fact_is_only_for_reading(full):
    c = card(full, "curious_fact")
    assert not c["scored"] and c["help"]["gist"] and "curious_fact" not in home(full)["score"]["categories"]
    assert answer(full, "curious_fact", "quiz", {"picks": {}}).status_code == 404


def test_conversation_checks():
    cat = CATEGORIES["conversation"]
    content, _ = run.write(cat, cat.cases[0], ["m"], transport=Models())
    assert [p.phrase for p in content.phrases] == ["no problem", "I’d love to", "see you then"]  # curly or straight quotes
    d = cat.draft.model_validate(cat.prepare(Models()._reply(cat.prompt(cat.cases[0]), "")[1]))
    with pytest.raises(ValueError, match="take turns"):
        cat.build(d.model_copy(update={"lines": d.lines[1:] + d.lines[:2]}), cat.cases[0])
    with pytest.raises(ValueError, match="not in the dialogue"):
        cat.build(d.model_copy(update={"phrases": [d.phrases[0].model_copy(update={"phrase": "love t"})]}), cat.cases[0])


def test_mistake_pairs_are_well_formed():
    for s in CATEGORIES["mistake"].subjects():
        wrong, right = s.split(" -> ")
        assert wrong != right and wrong[-1] in ".?" and right[-1] in ".?"


def test_clip_names_are_unique_across_cards(full):
    keys = [k for c in home(full)["cards"] for k in c["media"]["say"]]
    assert len(keys) == len(set(keys))
