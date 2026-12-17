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

P4 (animations):

```bash
(cd frontend && npm ci && npm run build)          # three.js scenes -> static/js/tech3d.js (tracked; rebuild after edits)
.venv/bin/python -m readout animate --date YYYY-MM-DD   # add P4 art fields to an older edition (1 small model call)
```

- Word Wall: one animated SVG per motif (`templates/partials/word_art.j2`, 13 motifs). The model picks the motif
  from a fixed list; if it doesn't, `scenes.motif_for` matches the meaning. Tap the art to replay it.
- Tech Word: the scene is chosen in code: term `animation:` in `topics.yaml` > topic `scene:` > keyword match
  (wishes) > the plain step-through. Seven three.js scenes (`frontend/tech3d/`: attention, vectors, chunks,
  agent_loop, layers, pipeline, sampling) plus the KV-cache demo. The model only writes the 3–8 object labels and
  the step captions (about 5 s a step, 15–30 s total); labels that don't fit fall back to the step-through.
  The bundle (MIT three.js, ~150 KB gzip) is self-hosted and lazy-loaded near the card. Without WebGL the step chips
  still work on their own.
- Comic: SVG backdrops for 7 scenes, 10 props, SFX bursts and actor actions (`templates/partials/comic.j2`), all picked
  from fixed lists in the model's JSON. The panels reveal one by one.
- Everything respects `prefers-reduced-motion`: CSS motion is off, and 3D tweens snap and render only on change.
- Manim is not used. On this aarch64 host it needs moderngl/pycairo built from source (a C++ compiler and the
  cairo/pango dev headers), which would mean system packages.
