# Daily Readout — "Roz ka Akhbaar"

Daily kids-newspaper-style reading edition. See `Plan.md` and `docs/workflow.md`.

```bash
~/.local/bin/uv sync                 # deps into .venv
./scripts/deploy_env.sh              # Secret Manager -> readout_db_url secret + chmod-600 .env (prints names only)
.venv/bin/python -m readout dbcheck  # test DB connection (no credentials printed)
.venv/bin/python -m pytest -q        # tests
.venv/bin/python -m readout migrate  # DB migrations (SQLite in data/ until READOUT_DB_URL is set)
.venv/bin/python -m readout secrets  # where each secret resolves from (never prints values)
.venv/bin/python -m readout render   # content/editions/*.json -> site/e/<date>/
.venv/bin/python -m readout serve    # http://127.0.0.1:8410/
```

P2 (generator):

```bash
.venv/bin/python -m readout wordbank-import   # one-time, idempotent: word bank -> DB (never into git)
.venv/bin/python -m readout papers-sync       # refresh content/papers.json from research-papers
.venv/bin/python -m readout generate          # today's edition: pick -> Ollama Cloud -> validate -> render -> publish
                                              #   --date YYYY-MM-DD  --force  --lite  --no-render  --no-audio
.venv/bin/python -m readout usage             # LLM calls / tokens / cost for a day
.venv/bin/python -m readout edition-token     # create readout_edition_token in Secret Manager (value never shown)
```

`POST /api/wish` (`{"text": "...", "priority": "normal|high"}`) queues a Curiosity Inbox wish:
3–280 chars, 5 per 10 min / 20 per day per IP. Generated editions are gitignored (only the two samples are tracked).

P3 (auth, answers, grading, score):

```bash
.venv/bin/python -m readout link --date YYYY-MM-DD               # clean edition URL (no token)
.venv/bin/python -m readout link --date YYYY-MM-DD --with-token  # adds ?t=… to stdout only; never paste into logs
systemctl --user restart readout.service                         # after code changes (127.0.0.1:8410)
```

Auth: every page and `/api/*` needs the edition token (Secret Manager `readout_edition_token`), except
`/healthz` and `/assets/`. Opening `/e/<date>/?t=<token>` once sets an HttpOnly, Secure, SameSite=Lax cookie
(an HMAC of the token, 180 days) and 303-redirects to the clean URL. Scripts can send `X-Readout-Token`.
Bad tokens get a locked 401 page and are rate limited; cross-site POSTs are refused.

API (all JSON, ≤16 KB):
- `GET /api/state?date=` — stored answers and grades, submit summary, live streak and yesterday's score.
- `POST /api/response {date, key, answer}` — one row per edition item (upsert). `key` is one of `word`/`interview`
  (`{text}`, graded by `grading.models`, temperature 0, schema-checked, rules fallback; the interview is answered once
  and its model answer is only returned afterwards), `ws` `{found}`, `quiz`/`sunday` `{answers}`, `spot` `{picks}`,
  `marks` `{asked,tech,comic,flashback}` (scored in code).
- `POST /api/grade {date, key}` — re-grade a text answer that got the rules fallback.
- `POST /api/read?date=&seconds=` — raw `audio/*` body (≤8 MB, never stored) → OpenAI `whisper-1`
  (Ollama has no audio model) → stumbled words.
- `POST /api/submit {date}` — total, streak, badges, Lafzi spaced repetition (first submit only), and the
  commit-3 hook stub (numbers-only summary in `data/score-summaries/`; P5 commits it).
