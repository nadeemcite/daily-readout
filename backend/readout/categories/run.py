"""Nightly content per category: pick -> write (retry, editor) or use a spare -> help per language -> audio -> refill spares.

Every category runs on its own, one after the other (low memory). A failure is recorded and the next one goes on.
Only a (model, prompt) pair that passed its evals is used; see evals.py.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from .. import llm
from ..config import load_config
from ..modelcall import Attempts, GenerationError, ask
from ..store import Store, as_date, as_json
from . import CATEGORIES, DEFAULTS, LANGS, Category, Ctx, review
from .base import HELP_SYSTEM, SYSTEM, check_language
from .story import THEMES

WORDS_FILE = Path(__file__).with_name("words.txt")
TRIES = 3
RECENT_TITLES = 8
HELP_WANT, HELP_ROUNDS = 5, 3   # editor score to stop at, and drafts per help text


def settings(key: str) -> dict[str, Any]:
    c = load_config()["categories"]
    return {**c["defaults"], **(c.get(key) or {})}


# ---------------------------------------------------------------- what is needed tonight
def users_of(st: Store, key: str) -> list[dict[str, Any]]:
    """Users with this category on. Nobody can switch everything off, so no rows means the default set."""
    default = "OR NOT EXISTS (SELECT 1 FROM user_categories c WHERE c.user_id = u.id)" if key in DEFAULTS else ""
    return st.all("SELECT u.id, u.help_lang FROM users u WHERE EXISTS (SELECT 1 FROM user_categories c "
                  f"WHERE c.user_id = u.id AND c.category = ?) {default}", (key,))


def langs_of(users: list[dict[str, Any]]) -> list[str]:
    have = {u["help_lang"] for u in users}
    return [lang for lang in LANGS if lang in have]


# ---------------------------------------------------------------- picks (code, not the model)
@lru_cache(maxsize=1)
def word_list() -> tuple[str, ...]:
    """The shared word list in a fixed shuffled order (the file is alphabetical)."""
    words = dict.fromkeys(WORDS_FILE.read_text(encoding="utf-8").split())
    return tuple(sorted(words, key=lambda w: hashlib.sha1(w.encode()).hexdigest()))


def _least_used(options: tuple[str, ...], used: dict[str, date]) -> str:
    """The first unused option, else the one used longest ago."""
    return min(options, key=lambda o: (used.get(o, date.min), options.index(o)))


def _used(st: Store, key: str) -> dict[str, date]:
    rows = st.all("SELECT topic, MAX(day) AS day FROM content_history WHERE category = ? GROUP BY topic", (key,))
    return {r["topic"]: as_date(r["day"]) or date.min for r in rows}


def pick(st: Store, day: date, key: str, *, spare: bool = False) -> Ctx:
    """Tonight's inputs. The same day always gives the same word, also when only one category is re-run."""
    used = _used(st, "vocabulary")
    reserved = [r["topic"] for r in st.all("SELECT topic FROM content_spares WHERE category = 'vocabulary'")]
    today = st.val("SELECT topic FROM content_history WHERE category = 'vocabulary' AND day = ?", (day.isoformat(),))
    free = tuple(w for w in word_list() if w not in reserved)
    word = today or _least_used(free, used)
    if spare:  # any other word: a spare must not give away tomorrow's
        word = _least_used(tuple(w for w in reversed(free) if w != word), used)
    recent_words = sorted((w for w, d in used.items() if d < day and w != word), key=lambda w: used[w], reverse=True)[:4]
    fill = [w for w in _by_day(day, spare) if w != word and w not in recent_words]
    words = (word, *recent_words, *fill)[:5]
    themes = _used(st, "story")
    titles = [r["title"] for r in st.all("SELECT title FROM content_history WHERE category = ? AND title IS NOT NULL "
                                         "AND day <> ? ORDER BY day DESC", (key, day.isoformat()))][:RECENT_TITLES]
    held = {r["topic"] for r in st.all("SELECT topic FROM content_spares WHERE category = 'story'")}
    options = THEMES[::-1] if spare else THEMES
    theme = _least_used(tuple(t for t in options if t not in held), themes)
    subject = ""
    if subjects := CATEGORIES[key].subjects():
        taken = {r["topic"] for r in st.all("SELECT topic FROM content_spares WHERE category = ?", (key,))}
        order = subjects[::-1] if spare else subjects
        subject = _least_used(tuple(s for s in order if s not in taken) or order, _used(st, key))
    return Ctx(day, word, words, theme, tuple(titles), subject)


def _by_day(day: date, spare: bool) -> list[str]:
    seed = f"{day}{spare}"
    return sorted(word_list(), key=lambda w: hashlib.sha1(f"{seed}{w}".encode()).hexdigest())[:10]


# ---------------------------------------------------------------- model calls
def _edited(name: str, models: list[str], draft: Callable[[str, list[str]], tuple[Any, str]], review_text: Callable[[Any], str],
            view: Callable[[Any], str], *, want: int, rounds: int, day: date, store: Store | None, attempts: Attempts,
            transport: llm.Transport | None) -> tuple[Any, str]:
    """An editor model reads every draft and its notes go into the next one. Stops at the first draft with accuracy
    `want`, else takes the best acceptable one of `rounds` drafts (raises GenerationError if there is none)."""
    best: tuple[int, Any, str] | None = None
    notes = ""
    for i in range(rounds):
        order = models[i % len(models):] + models[:i % len(models)]  # a rejected draft goes to the next model
        try:
            made, model = draft(notes, _at_least_two(order))
        except GenerationError:
            if best is None:
                raise
            break
        try:
            v = review.verdict(review_text(made), settings("editor"), purpose="editor", day=day, store=store,
                               attempts=attempts, transport=transport)
        except GenerationError as e:  # the draft passed every rule check; a missing editor must not cost the day
            attempts.log.append(f"no editor review: {e}")
            best = best or (0, made, model)
            break
        total = 2 * v.accuracy + v.fun + v.level
        if v.good and (best is None or total > best[0]):
            best = (total, made, model)
        if v.good and v.accuracy >= want:
            break
        said = "; ".join(v.problems)[:900] or "it is not lively enough"
        attempts.log.append(f"editor sent back draft {i + 1} by {model}: {said[:200]}")
        notes = (f"\n\nAn editor found these problems in your last version: {said}\nLast version:\n"
                 f"{view(made)[:2500]}")
    if best is None:
        raise GenerationError(f"{name}: the editor rejected {rounds} drafts")
    return best[1], best[2]


def write(cat: Category, ctx: Ctx, models: list[str], *, store: Store | None = None, attempts: Attempts | None = None,
          transport: llm.Transport | None = None) -> tuple[Any, str]:
    """English content for one category, checked by code and by the editor (raises GenerationError)."""
    cfg, attempts = settings(cat.key), attempts or Attempts()

    def draft(notes: str, order: list[str]) -> tuple[Any, str]:
        built: dict[str, Any] = {}

        def check(d: Any) -> None:
            built["content"] = cat.build(d, ctx)

        if notes:
            notes += "\nIf the idea itself does not work, use a new and simpler idea."
        _, model = ask(cat.draft, cat.prompt(ctx) + notes, system=SYSTEM, purpose=cat.key,
                       temperature=float(cfg["temperature"]), max_tokens=int(cfg["max_tokens"]), day=ctx.day, store=store,
                       models=order, check=check, attempts=attempts, transport=transport, prepare=cat.prepare, tries=TRIES)
        return built["content"], model

    content, model = _edited(cat.key, models, draft, lambda c: review.content_prompt(cat, c), cat.review_view,
                             want=int(cfg["want"]), rounds=int(settings("editor")["rounds"]), day=ctx.day, store=store,
                             attempts=attempts, transport=transport)
    return cat.finish(content, {"day": ctx.day, "store": store, "models": _at_least_two([model]),
                                "attempts": attempts, "transport": transport}), model


def write_help(cat: Category, content: Any, lang: str, models: list[str], *, day: date, store: Store | None = None,
               attempts: Attempts | None = None, transport: llm.Transport | None = None) -> tuple[Any, str]:
    """Help in one language for existing content, checked the same way (raises GenerationError)."""
    attempts = attempts or Attempts()

    def check(h: Any) -> None:
        check_language(h, lang)
        cat.check_help(content, h)

    def draft(notes: str, order: list[str]) -> tuple[Any, str]:
        return ask(cat.help, help_prompt(cat, content, lang) + notes, system=HELP_SYSTEM, purpose=f"help:{cat.key}:{lang}",
                   temperature=0.0, max_tokens=int(settings("help")["max_tokens"]), day=day, store=store,
                   models=order, check=check, attempts=attempts, transport=transport)

    return _edited(f"help:{cat.key}:{lang}", models, draft,
                   lambda h: review.help_prompt(cat.help_prompt(content), LANGS[lang], dumps(h)), dumps,
                   want=HELP_WANT, rounds=HELP_ROUNDS, day=day, store=store, attempts=attempts, transport=transport)


def help_prompt(cat: Category, content: Any, lang: str) -> str:
    return (f"{cat.help_prompt(content)}\n\nWrite every explanation in {LANGS[lang]}. "
            "Keep only the English word being explained in English.")


def _at_least_two(models: list[str]) -> list[str]:
    return models * 2 if len(models) == 1 else models  # one model still gets a retry with the error fed back


# ---------------------------------------------------------------- storage
def _remember(st: Store, day: date, cat: Category, content: Any, ctx: Ctx) -> None:
    topic, title = cat.topic(content, ctx)
    st.run("DELETE FROM content_history WHERE day = ? AND category = ?", (day.isoformat(), cat.key))
    st.run("INSERT INTO content_history (day, category, topic, title) VALUES (?, ?, ?, ?)",
           (day.isoformat(), cat.key, topic, title))


def _save(st: Store, day: date, cat: Category, content: Any, model: str | None, spare: bool, ctx: Ctx) -> int:
    cid = st.insert(f"INSERT INTO daily_content (day, category, content, model, spare) VALUES (?, ?, {st.json_param()}, ?, ?)",
                    (day.isoformat(), cat.key, content.model_dump_json(), model, int(spare)))
    _remember(st, day, cat, content, ctx)
    st.commit()
    return cid


def load(st: Store, day: date, key: str) -> tuple[int, Any] | None:
    r = st.one("SELECT id, content FROM daily_content WHERE day = ? AND category = ?", (day.isoformat(), key))
    return (int(r["id"]), CATEGORIES[key].content.model_validate(as_json(r["content"]))) if r else None


def _take_spare(st: Store, day: date, cat: Category) -> int | None:
    r = st.one("SELECT id, topic, content, model FROM content_spares WHERE category = ? ORDER BY id LIMIT 1", (cat.key,))
    if not r:
        return None
    content = cat.content.model_validate(as_json(r["content"]))
    st.run("DELETE FROM content_spares WHERE id = ?", (r["id"],))
    # the topic was chosen when the spare was made; only a story's topic is not in its content
    return _save(st, day, cat, content, r["model"], True, Ctx(day, "", theme=r["topic"], subject=r["topic"]))


# ---------------------------------------------------------------- the nightly steps
def generate(st: Store, day: date, *, transport: llm.Transport | None = None, audio: bool = True,
             spares: bool = True) -> dict[str, dict[str, Any]]:
    """Everything needed for `day`. Safe to re-run: what exists is kept. Never raises for one category."""
    out: dict[str, dict[str, Any]] = {}
    for cat in CATEGORIES.values():
        users = users_of(st, cat.key)
        if not users:
            continue
        r = out[cat.key] = {"ok": False, "result": "", "notes": []}
        try:
            _one(st, day, cat, langs_of(users), r, transport, audio)
        except Exception as e:  # noqa: BLE001 - one category never takes the others down
            st.rollback()
            r["ok"] = False
            r["result"] = f"{r['result']} FAILED: {type(e).__name__}: {str(e)[:200]}".strip()
    if spares:
        for key in out:
            try:
                refill(st, CATEGORIES[key], day, transport=transport)
            except Exception as e:  # noqa: BLE001 - tomorrow night tries again
                st.rollback()
                out[key]["notes"].append(f"no new spare: {str(e)[:200]}")
    return out


def _one(st: Store, day: date, cat: Category, langs: list[str], r: dict[str, Any], transport: Any, audio: bool) -> None:
    from .evals import approved

    attempts = Attempts()
    row = load(st, day, cat.key)
    if row:
        r["result"] = "exists"
    else:
        ctx = pick(st, day, cat.key)
        try:
            models = approved(cat, settings(cat.key)["models"])
            if not models:
                raise GenerationError("no configured model has passed the evals for the current prompt")
            content, model = write(cat, ctx, models, store=st, attempts=attempts, transport=transport)
            _save(st, day, cat, content, model, False, ctx)
            r["result"] = f"via {model}"
        except GenerationError as e:
            r["notes"] += [*attempts.log, str(e)]
            if _take_spare(st, day, cat) is None:
                r["result"] = "MISSING: the models failed and there is no spare"
                return
            r["result"] = "spare"
        row = load(st, day, cat.key)
    assert row is not None
    cid, content = row
    r["ok"] = True

    _add_help(st, day, cat, cid, content, langs, r, transport)
    if audio and (n := build_audio(day, cat, content)):
        r["result"] += f", {n}"


def _add_help(st: Store, day: date, cat: Category, cid: int, content: Any, langs: list[str], r: dict[str, Any],
              transport: Any = None) -> None:
    """The missing help texts for one piece of content; the outcome goes into r."""
    from .evals import approved

    done = {x["lang"] for x in st.all("SELECT lang FROM content_help WHERE content_id = ?", (cid,))}
    for lang in (x for x in langs if x not in done):
        attempts = Attempts()
        try:
            models = approved(cat, settings("help")["models"][lang], lang)
            if not models:
                raise GenerationError("no configured model has passed the evals for the current prompt")
            h, model = write_help(cat, content, lang, models, day=day, store=st, attempts=attempts, transport=transport)
        except GenerationError as e:
            r["ok"] = False
            r["result"] += f", no {lang} help"
            r["notes"] += [*attempts.log, str(e)]
            continue
        st.run(f"INSERT INTO content_help (content_id, lang, help, model) VALUES (?, ?, {st.json_param()}, ?) "
               "ON CONFLICT (content_id, lang) DO NOTHING",
               (cid, lang, h.model_dump_json(), model))
        st.commit()
        done.add(lang)
    if done:
        r["result"] += f", help: {'/'.join(sorted(done))}"


def help_now(st: Store, day: date, lang: str, keys: list[str], *, transport: Any = None) -> dict[str, dict[str, Any]]:
    """Help for content that is already out: a reader just chose a language nobody used before."""
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        if row := load(st, day, key):
            r = out[key] = {"ok": True, "result": "", "notes": []}
            _add_help(st, day, CATEGORIES[key], *row, [lang], r, transport)
    return out


def refill(st: Store, cat: Category, day: date, *, transport: llm.Transport | None = None) -> bool:
    """Make one spare if this category has fewer than config `spares`."""
    from .evals import approved

    have = int(st.val("SELECT COUNT(*) FROM content_spares WHERE category = ?", (cat.key,)))
    models = approved(cat, settings(cat.key)["models"])
    if have >= int(load_config()["categories"]["spares"]) or not models:
        return False
    ctx = pick(st, day + timedelta(days=have + 1), cat.key, spare=True)
    content, model = write(cat, ctx, models, store=st, transport=transport)
    st.run(f"INSERT INTO content_spares (category, topic, content, model) VALUES (?, ?, {st.json_param()}, ?)",
           (cat.key, cat.topic(content, ctx)[0], content.model_dump_json(), model))
    st.commit()
    return True


def audio_dir(day: date, key: str) -> Path:
    from .. import tts

    return tts.AUDIO_DIR / day.isoformat() / key


def build_audio(day: date, cat: Category, content: Any) -> str:
    """Phonon audio, English only. What is already built is reused."""
    from .. import tts

    track, clips = cat.speech(content)
    if not (track or clips) or not tts.settings()["enabled"] or not tts.available():
        return ""
    folder, parts = audio_dir(day, cat.key), []
    if track:
        parts.append(f"{tts.build_track(track, folder)['duration']:.0f}s audio")
    if clips:
        parts.append(f"{len(tts.build_clip_files(clips, folder))} clips")
    return " + ".join(parts)


def dumps(content: Any, *, drop: tuple[str, ...] = ()) -> str:
    return json.dumps(content.model_dump(mode="json", exclude=set(drop)), ensure_ascii=False)
