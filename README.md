# Daily Reader

A small page of English to read, listen to, learn from and play with, every day. Help notes come in Hinglish, Hindi or Thai. (The repo, services and URL still use the old name, "readout".) See `Plan.md`, `docs/workflow.md` and `docs/restructure-plan.md`.

## Layout (since the restructure)

- `frontend/`: Next.js app (today `/`, an older day `/d/<date>`, `/profile`). `npm run dev` with `BACKEND_URL=http://127.0.0.1:<api port>`.
- `backend/`: FastAPI JSON API, sign-in, grading, the nightly generator. **All `readout` commands below run from `backend/`.**
- Multi-user: any Google account can sign in. Each reader's answers, scores, streak and profile (display name; the `@username` is assigned)
  and list of words to revise are their own. Non-owners have daily caps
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

Other commands:

```bash
.venv/bin/python -m readout wordbank-import   # one-time, idempotent: word bank -> DB (never into git)
.venv/bin/python -m readout papers-sync       # refresh content/papers.json from research-papers
.venv/bin/python -m readout usage             # LLM calls / tokens / cost for a day
.venv/bin/python -m readout edition-token     # create readout_edition_token in Secret Manager (value never shown)
```

The `editions`/`items`/`responses`/`wishes` tables belong to the old one-page edition. Nothing writes them now; the nightly
cleanup keeps their tech words, interview angles and papers in `content_history`, so those don't repeat.

Auth, answers, grading, score:

```bash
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
  limited. Cross-site POSTs are refused. There is no time lock: once signed in, every open day can be read at any hour.

API (all JSON, ≤16 KB; `readout/reader.py`):
- `GET /api/home?day=` — the reader's cards with content, help, audio links and saved answers; score, streak, open days, words to revise.
- `POST /api/answer {id, part, answer}` — `id` is the card's content. Parts: vocabulary `sentence` `{text}` (graded by
  `grading.models`, temperature 0, schema-checked, rules fallback), puzzles `ws` `{found}`, `quiz` and `spot` `{picks}` (in code).
- `POST /api/read?id=&seconds=` — raw `audio/*` body (≤8 MB, never stored) → OpenAI `whisper-1` → stumbled words.
- `POST /api/revise {id, text}` — one word from the reader's list.
- `GET`/`PATCH /api/me` — profile, `help_lang`, `categories`. A newly chosen language gets today's help at once, in the background.

Rules:
- The reading day changes at midnight where the reader is: the newest day with content that has started there. The page sends the
  browser's timezone in a `tz` cookie (not stored in the DB); without one India's date is used. Days that have not started give 404. Any scored activity or one revised word counts it for the streak.
- `POST /api/ask` — Curiosity Inbox (`inbox.py`): `{text}` adds a question (at most 4 waiting), `{remove: id}` takes one back.
  The next edition has a private "You asked" card; it has its own evals (`--category you_asked`) and gives no score or streak.
- Each scoring category gives 10 points; the better of two tries counts. A day keeps the categories it was scored on.
- Answers to an older day change that day's score and count for today's streak.
- A word joins the reader's list when they answer the vocabulary card. Up to 5 due words a day; missed +1 day, close +3, correct +7/14/30.
- Every night, content older than 14 days goes, with its audio and answers. Streaks, scores and word lists stay (`cleanup.py`).

Voice: **Phonon only** (Gradium `phonon-31m-en`). The browser's own speech voice is never used.
- Pre-built by the nightly job, through `ptts` in-process: the story track plus vocabulary clips (`word`, `wordSlow` = the same clip slowed with ffmpeg `atempo`,
  `ex0`/`ex1`). Clips are content-hashed in `data/audio/<date>/<category>/clip-*.mp3` and served at `/media/<date>/<category>/`.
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
  edition, ~30 s of synthesis). Audio is skipped while he is recording. The meanings are the story's
  `glossary`, written by one extra model call at generation time (temperature 0; never fatal: a word
  with no meaning still plays).

Art: comic backdrops, props, moods and actions are fixed SVGs in `frontend/src/components/day/art.ts`; the model picks from fixed
lists. Everything respects `prefers-reduced-motion`.

P5 (automation):

```bash
.venv/bin/python -m readout daily --dry-run [--date D | --now 2026-12-26T13:00]  # which day, and the plan, writes nothing
.venv/bin/python -m readout automation status|arm|disarm   # the timer does nothing until armed
.venv/bin/python -m readout alerts [--all] [--json] [--ack ID ... | --ack-all]
```

- Timer: `deploy/systemd/readout-daily.{service,timer}` (copied to `~/.config/systemd/user/`), at 13:00, 14:00 and 17:00 UTC.
  A day's content is ready before that day starts in Japan (15:00 UTC the day before): 13:00 makes it, 14:00 tries again, and
  17:00 adds what readers changed since (`schedule.day_for`). `Persistent=false`: a missed slot is not replayed at boot.
- Flow: each category in turn (content, help, audio), then one waiting question per reader, then the 14-day cleanup.
  Re-running a date never duplicates anything. Nothing is committed or pushed to git.
- Privacy: this repo is public, so editions, answers and the word bank are never committed.
- Alerts: `data/alerts.jsonl` holds one JSON line per alert; `data/status.json` holds the last run's step results,
  armed, the next run times and the unacknowledged count. Messages are scrubbed of tokens.

Categories (`backend/readout/categories/`): vocabulary, story, puzzles, comic (on by default), and idiom, conversation, mistake,
tech word, interview, research paper, curious fact (added from the profile). Each is made, checked and scored on its own.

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
