# Daily Reader

Daily kids-newspaper-style reading edition. (The repo, services and URL still use the old name, "readout".) See `Plan.md`, `docs/workflow.md` and `docs/restructure-plan.md`.

## Layout (since the restructure)

- `frontend/`: Next.js app (archive `/`, edition `/e/<date>`, `/profile`). `npm run dev` with `BACKEND_URL=http://127.0.0.1:<api port>`.
- `backend/`: FastAPI JSON API, sign-in, grading, the nightly generator. **All `readout` commands below run from `backend/`.**
- Multi-user: any Google account can sign in. Each reader's answers, scores, streak and profile (name + `@username`)
  are their own. Wishes and the word bank are owner-only for now. Non-owners have daily caps
  (`users.daily_caps` in `backend/config.yaml`).

## Deploy

```bash
docker compose build                                   # readout-api + readout-web images
systemctl --user restart readout-docker.service        # secrets -> tmpfs env, then compose up (Caddy on 127.0.0.1:8410)
docker compose ps; docker compose logs -f api          # status / logs
```

The Cloudflare Tunnel points at `127.0.0.1:8410` (Caddy). Caddy sends `/api`, `/auth`, `/media`, `/assets`, `/login`
and `/healthz` to the API (:8441) and everything else to Next (:8440). The nightly job stays on the host:
`readout-daily.timer` runs `backend/.venv/bin/python -m readout daily` (Phonon model cache, gcloud).
Rollback to the pre-restructure app: `systemctl --user disable --now readout-docker && git checkout 73da37a && systemctl --user enable --now readout`
(the root `data` symlink and root `.venv` are kept for that).

## Backend commands (run from `backend/`)

```bash
~/.local/bin/uv sync                 # deps into .venv
./scripts/deploy_env.sh              # Secret Manager -> readout_db_url secret + chmod-600 .env (prints names only)
.venv/bin/python -m readout dbcheck  # test DB connection (no credentials printed)
.venv/bin/python -m pytest -q        # tests
.venv/bin/python -m readout migrate  # DB migrations (SQLite in data/ until READOUT_DB_URL is set)
.venv/bin/python -m readout secrets  # where each secret resolves from (never prints values)
.venv/bin/python -m readout serve    # the API alone, on http://127.0.0.1:8410/
```

P2 (generator):

```bash
.venv/bin/python -m readout wordbank-import   # one-time, idempotent: word bank -> DB (never into git)
.venv/bin/python -m readout papers-sync       # refresh content/papers.json from research-papers
.venv/bin/python -m readout generate          # today's edition: pick -> Ollama Cloud -> validate -> publish -> audio
                                              #   --date YYYY-MM-DD  --force  --lite  --no-audio
.venv/bin/python -m readout usage             # LLM calls / tokens / cost for a day
.venv/bin/python -m readout edition-token     # create readout_edition_token in Secret Manager (value never shown)
```

`POST /api/wish` (`{"text": "...", "priority": "normal|high"}`) queues a Curiosity Inbox wish:
3–280 chars, 5 per 10 min / 20 per day per IP. Generated editions are gitignored (only the sample is tracked).

P3 (auth, answers, grading, score):

```bash
.venv/bin/python -m readout link --date YYYY-MM-DD               # clean edition URL (tokens never go in URLs)
docker compose build api && systemctl --user restart readout-docker  # after code changes (127.0.0.1:8410)
```

Auth: Sign in with Google (OAuth 2.0 Authorization Code flow, `readout/auth.py`). Every page and `/api/*` needs a
signed-in session, except `/healthz`, `/assets/`, `/favicon.ico`, `/robots.txt`, `/login` and `/auth/*`.
- `GET /login` is the themed sign-in page. Signed-out pages 302 to `/login?next=<path>`; `/api/*` gets 401 JSON.
- `GET /auth/google` 302s to Google (`scope=openid email profile`). The CSRF `state` and the `next` path (only
  same-site relative paths: no `//`, scheme or backslash) are kept in a signed, HttpOnly cookie for 10 minutes.
- `GET /auth/google/callback` (wired as `https://read.devnadeem.com/auth/google/callback`; env `PUBLIC_BASE_URL`
  overrides the base) checks the state, exchanges the code, reads the OpenID userinfo, and requires
  `email_verified` to be true and the email to be on the allowlist (env `READOUT_ALLOWED_EMAILS`, default Nadeem's
  Gmail). Anyone else gets a 403 "access is restricted" page with a link to try another account.
- On success, `readout_auth` is set: email + issued/expiry, HMAC-SHA256 signed, Secure, HttpOnly, SameSite=Lax,
  180 days, with the expiry checked server-side. `GET /auth/logout` clears it.
- Secrets: GSM `google_oauth_client_id`, `google_oauth_client_secret` (env `GOOGLE_OAUTH_CLIENT_ID` / `_SECRET`).
  Signing key: env `READOUT_SESSION_SECRET`, else `readout_edition_token`, else derived from the client secret;
  with none, nobody is signed in.
- The old `?t=` link login is removed. Local scripts may still send `X-Readout-Token`; bad tokens are rate
  limited. Cross-site POSTs are refused. There is no time lock: once signed in, every edition opens at any hour.

API (all JSON, ≤16 KB):
- `GET /api/state?date=` — stored answers and grades, submit summary, live streak and yesterday's score.
- `POST /api/response {date, key, answer}` — one row per edition item (upsert). `key` is one of `word`/`interview`
  (`{text}`, graded by `grading.models`, temperature 0, schema-checked, rules fallback; the interview is answered once
  and its model answer is only returned afterwards), `ws` `{found}`, `quiz` `{answers}`, `spot` `{picks}`,
  `marks` `{asked,tech,comic,flashback}` (scored in code).
- `POST /api/grade {date, key}` — re-grade a text answer that got the rules fallback.
- `POST /api/read?date=&seconds=` — raw `audio/*` body (≤8 MB, never stored) → OpenAI `whisper-1`
  (Ollama has no audio model) → stumbled words.
- `POST /api/submit {date}` — total, streak, badges, and Lafzi spaced repetition (first submit only).

Voice: **Phonon only** (Gradium `phonon-31m-en`). The browser's own speech voice is never used.
- Pre-built, when an edition is generated (`readout generate`, `readout daily`, `readout tts`), through `ptts` in-process:
  the Read-Aloud story track plus Word Wall clips (`word`, `wordSlow` = the same clip slowed with ffmpeg `atempo`,
  `ex0`/`ex1`). Clips are content-hashed in `data/audio/<date>/clip-*.mp3` and served at `/media/<date>/`.
- On demand, for text with no pre-built clip: the page calls `POST /api/speak {text}` (signed in, ≤2000 chars,
  30 per 10 min / 200 per day). The app forwards it to the local audio server (`~/projects/audio-server`, same
  Phonon model, OpenAI-style `POST /v1/audio/speech`) at `tts.server_url` (default `http://127.0.0.1:8430`; env
  `READOUT_AUDIO_SERVER_URL` overrides it). Results are cached in `data/audio/ondemand/`. A token (secret
  `audio_server_token`) is sent only to a non-local URL; the browser never sees the server or the token.
- Speech-to-text for his recordings: OpenAI `whisper-1` (~$0.006/min) with a filler-filled `stt.prompt`, so it
  writes uh/um/hmm instead of tidying them away. `grading.fluency` counts fillers, long pauses (≥0.7 s), words per
  minute and repeats; saved as `feedback.fluency` in the read response and shown under the score. Fillers are removed
  before stumble detection. ElevenLabs Scribe v3 is wired in (`provider: elevenlabs`) but off: on this plan it keeps
  every recording in the account history (zero-retention needs Enterprise).
- Tap a word in the Read-Aloud story (click/tap only, never hover): a tooltip shows the word, its part of speech
  and what it means *in that story*, and the word's own Phonon clip plays (`w:<word>` clips, about 100 per
  edition, ~30 s of synthesis). Audio is skipped while he is recording. The meanings are the edition's
  `read_aloud.glossary`, written by one extra model call at generation time (temperature 0; never fatal: a word
  with no meaning still plays). `readout glossary [--date D] [--force]` backfills older editions, then builds their word clips.

P4 (animations):

```bash
.venv/bin/python -m readout animate --date YYYY-MM-DD   # add P4 art fields to an older edition (1 small model call)
```

- Word Wall: one animated SVG per motif (`frontend/src/components/edition/art.ts`, 13 motifs). The model picks the motif
  from a fixed list; if it doesn't, `scenes.motif_for` matches the meaning. Tap the art to replay it.
- Tech Word: the scene is chosen in code: term `animation:` in `topics.yaml` > topic `scene:` > keyword match
  (wishes) > the plain step-through. Seven three.js scenes (`frontend/src/tech3d/`: attention, vectors, chunks,
  agent_loop, layers, pipeline, sampling) plus the KV-cache demo. The model only writes the 3–8 object labels and
  the step captions (about 5 s a step, 15–30 s total); labels that don't fit fall back to the step-through.
  The bundle (MIT three.js, ~150 KB gzip) is self-hosted and lazy-loaded near the card. Without WebGL the step chips
  still work on their own.
- Comic: SVG backdrops for 7 scenes, 10 props, SFX bursts and actor actions (also in `art.ts`), all picked
  from fixed lists in the model's JSON. The panels reveal one by one.
- Everything respects `prefers-reduced-motion`: CSS motion is off, and 3D tweens snap and render only on change.
- Manim is not used. On this aarch64 host it needs moderngl/pycairo built from source (a C++ compiler and the
  cairo/pango dev headers), which would mean system packages.

P5 (automation):

```bash
.venv/bin/python -m readout daily --dry-run [--date D | --now 2026-12-21T15:30]  # gate and plan, writes nothing
.venv/bin/python -m readout automation status|arm|disarm   # the timer does nothing until armed
.venv/bin/python -m readout alerts [--all] [--json] [--ack ID ... | --ack-all]
```

- Timer: `deploy/systemd/readout-daily.{service,timer}` (copied to `~/.config/systemd/user/`). It fires at 14:00,
  15:30 and 17:00 UTC. `readout daily` maps each firing with `schedule.slot()` to the zone of that date
  (`timezone_schedule`): since 21 Dec 2026 (IST) the main run is 15:30 UTC (21:00 local) and the catch-up 17:00 UTC.
  The catch-up runs only if that date is not in `completed_runs` in `data/status.json`. `Persistent=false`, so a
  missed slot is not replayed at boot.
- Flow: generate (first model, next model, first model again, then lite) -> publish -> audio for that edition.
  Re-running a date never duplicates anything. Nothing is committed or pushed to git.
- Privacy: this repo is public, so editions, answers and the word bank are never committed.
- Alerts: `data/alerts.jsonl` holds one JSON line per alert; `data/status.json` holds the last run's step results,
  armed, the next run times and the unacknowledged count. Messages are scrubbed of tokens.

Categories (replan stage 2, `backend/readout/categories/`): content is moving from one fixed page to separate
categories: vocabulary, story, puzzles, comic. The nightly job already makes them, next to the old edition; the pages
that show them come in stage 3.

```bash
.venv/bin/python -m readout categories status                 # who needs what, spares, which models are approved
.venv/bin/python -m readout categories generate [--date D]    # what the nightly job does; safe to re-run
.venv/bin/python -m readout categories evals [--category story] [--lang thai] [--model M] [--show] [--approve]
```

- One module per category: prompt, schema, rule checks, eval cases, help text. Its models are in `config.yaml` under
  `categories`. Only categories that some user has on are made, one after the other; one failing never stops the rest.
- Flow: code picks the word (`words.txt`, never anyone's private list) and theme -> the model writes -> rule checks ->
  an editor model sends weak drafts back -> help in each language in use (separate calls,
  read by the editor too) -> Phonon audio. If every
  try fails, a ready-made spare goes out; each night refills up to two spares per category.
- Evals: five fixed cases per category and per help language, scored by a judge model that is neither the writer nor the
  editor, and that must also reject a spoiled copy. `--approve` writes passes to `approved.json` with a fingerprint of
  the prompt and settings. The nightly job uses only approved models, so after changing a prompt or model run its evals
  again (a test fails until you do). A full run is several hundred model calls and can use up the provider's session limit:
  run one category at a time, and not in the hours before the nightly job.
- Tables: `daily_content`, `content_help`, `content_spares`, `content_history` (outlives the content, so nothing repeats
  soon), `content_answers`, `user_categories`, `users.help_lang`.

Backup:

```bash
deploy/backup/backup-db.sh     # pg_dump of the whole database -> ~/backups/readout/daily, newest 14 kept
```

`deploy/systemd/readout-backup.{service,timer}` runs it every day at 18:00 UTC (and at the next boot if it was
missed). Restore with `pg_restore --no-owner --no-privileges -d <empty database URL> <file>` (PostgreSQL 18).
