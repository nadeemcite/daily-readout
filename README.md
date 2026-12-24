# Daily Readout — "Roz ka Akhbaar"

Daily kids-newspaper-style reading edition. See `Plan.md`, `docs/workflow.md` and `docs/restructure-plan.md`.

## Layout (since the restructure)

- `frontend/`: Next.js app (archive `/`, edition `/e/<date>`, `/profile`). `npm run dev` with `BACKEND_URL=http://127.0.0.1:<api port>`.
- `backend/`: FastAPI JSON API, sign-in, grading, the nightly generator. **All `readout` commands below run from `backend/`.**
- Multi-user: any Google account can sign in. Each reader's answers, scores, streak and profile (name + `@username`)
  are their own. Wishes, the word bank, Todoist and score commits are owner-only for now. Non-owners have daily caps
  (`users.daily_caps` in `backend/config.yaml`).

## Deploy

```bash
docker compose build                                   # readout-api + readout-web images
systemctl --user restart readout-docker.service        # secrets -> tmpfs env, then compose up (Caddy on 127.0.0.1:8410)
docker compose ps; docker compose logs -f api          # status / logs
```

The Cloudflare Tunnel points at `127.0.0.1:8410` (Caddy). Caddy sends `/api`, `/auth`, `/media`, `/assets`, `/login`
and `/healthz` to the API (:8441) and everything else to Next (:8440). The nightly job stays on the host:
`readout-daily.timer` runs `backend/.venv/bin/python -m readout daily` (Phonon model cache, git hook, gcloud).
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
  and its model answer is only returned afterwards), `ws` `{found}`, `quiz`/`sunday` `{answers}`, `spot` `{picks}`,
  `marks` `{asked,tech,comic,flashback}` (scored in code).
- `POST /api/grade {date, key}` — re-grade a text answer that got the rules fallback.
- `POST /api/read?date=&seconds=` — raw `audio/*` body (≤8 MB, never stored) → OpenAI `whisper-1`
  (Ollama has no audio model) → stumbled words.
- `POST /api/submit {date}` — total, streak, badges, Lafzi spaced repetition (first submit only), and the
  commit-3 hook (numbers-only summary in `data/score-summaries/`, committed to `public/scores/` when armed).

Voice: **Phonon only** (Gradium `phonon-31m-en`). The browser's own speech voice is never used.
- Pre-built, when an edition is rendered (`readout render`, `readout daily`, `readout tts`), through `ptts` in-process:
  the Read-Aloud story track plus Word Wall clips (`word`, `wordSlow` = the same clip slowed with ffmpeg `atempo`,
  `ex0`/`ex1`). Clips are content-hashed in `data/audio/<date>/clip-*.mp3` and copied next to the edition page.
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
  with no meaning still plays). `readout glossary [--date D] [--force]` backfills older editions, then renders.

P4 (animations):

```bash
(cd ../frontend && npm ci && npm run bundle-legacy-3d)  # three.js scenes -> backend/static/js/tech3d.js (legacy page; Next imports them directly)
.venv/bin/python -m readout animate --date YYYY-MM-DD   # add P4 art fields to an older edition (1 small model call)
```

- Word Wall: one animated SVG per motif (`templates/partials/word_art.j2`, 13 motifs). The model picks the motif
  from a fixed list; if it doesn't, `scenes.motif_for` matches the meaning. Tap the art to replay it.
- Tech Word: the scene is chosen in code: term `animation:` in `topics.yaml` > topic `scene:` > keyword match
  (wishes) > the plain step-through. Seven three.js scenes (`frontend/src/tech3d/`: attention, vectors, chunks,
  agent_loop, layers, pipeline, sampling) plus the KV-cache demo. The model only writes the 3–8 object labels and
  the step captions (about 5 s a step, 15–30 s total); labels that don't fit fall back to the step-through.
  The bundle (MIT three.js, ~150 KB gzip) is self-hosted and lazy-loaded near the card. Without WebGL the step chips
  still work on their own.
- Comic: SVG backdrops for 7 scenes, 10 props, SFX bursts and actor actions (`templates/partials/comic.j2`), all picked
  from fixed lists in the model's JSON. The panels reveal one by one.
- Everything respects `prefers-reduced-motion`: CSS motion is off, and 3D tweens snap and render only on change.
- Manim is not used. On this aarch64 host it needs moderngl/pycairo built from source (a C++ compiler and the
  cairo/pango dev headers), which would mean system packages.

P5 (automation):

```bash
.venv/bin/python -m readout daily --dry-run [--date D | --now 2026-12-21T15:30]  # gate, plan, Todoist payload (token masked)
.venv/bin/python -m readout automation status|arm|disarm   # the timer does nothing until armed
.venv/bin/python -m readout alerts [--all] [--json] [--ack ID ... | --ack-all]
.venv/bin/python -m readout todoist --date D [--dry-run]    # idempotent: one task per edition
.venv/bin/python -m readout scores-sync                      # commit-3 catch-up (+ push)
.venv/bin/python -m readout sunday --date D [--no-cover]     # rebuild a Sunday special by hand
```

- Timer: `deploy/systemd/readout-daily.{service,timer}` (copied to `~/.config/systemd/user/`). It fires at 14:00,
  15:30 and 17:00 UTC. `readout daily` maps each firing with `schedule.slot()` to the zone of that date
  (`timezone_schedule`), which is deterministic and needs no edit on the switch day:

  | Dates | Main run, 21:00-21:44 local | Catch-up, 22:30-23:14 local | Does nothing |
  |---|---|---|---|
  | up to 20 Dec 2026 (ICT, UTC+7) | 14:00 UTC | 15:30 UTC | 17:00 UTC |
  | from 21 Dec 2026 (IST, UTC+5:30) | 15:30 UTC | 17:00 UTC | 14:00 UTC |

  The catch-up is only for a main run that was missed (downtime) or failed. It runs only if that date is not in
  `completed_runs` in `data/status.json`, which records each fully successful run, scheduled or manual. Otherwise
  it skips at once without touching the LLM, git or Todoist. If it does run, the existing idempotency still holds:
  - an existing edition is reused;
  - unchanged public files make no commit;
  - the Todoist task is found by its edition URL, so no duplicate is created.

  `Persistent=false`, so a missed slot is not replayed at boot.
- Flow:
  1. Score catch-up.
  2. Generate: first model, next model, first model again, then lite (a forced lite run if even that fails).
  3. Sunday special.
  4. Render + audio, then publish.
  5. Commit 1: `public/editions/<date>.json`.
  6. Commit 2: `public/assets/<date>.json`, plus the Sunday cover.
  7. Push `main`: through the normal gh credential helper and the global pre-push hook, never `--no-verify`.
  8. Todoist.
  9. Commit 3: `public/scores/<date>.json`. It is pushed from a background thread after he submits, and the next
     daily run retries it if that failed.

  Re-running a date never duplicates anything. Only those paths are committed, so other changes in the working tree
  are left alone.
- Privacy: the repo is public, so editions, answers and the word bank are never committed. Each `public/` file
  holds the following, and `gitflow.assert_public` refuses word, meaning, answer or feedback keys:
  - edition metadata: number, kind, sections, the public tech term, paper and counts;
  - hashes and sizes of the published files;
  - the numbers-only score.

  A tech term that came from one of his wishes is left out.
- Todoist (secret `todoist_token` = GSM `todist_api_key`, API v1):
  - content `📰 Reading Task` in his Inbox, label `reading`;
  - description is the clean edition link `https://read.devnadeem.com/e/<date>/` (no token; `link_with_token` is ignored, and older
    tasks whose links carry `?t=` are still found as duplicates);
  - due 01:30 local the next day, plus a 22:30 reminder (best effort: needs Todoist Pro);
  - task ids are kept in `data/todoist.json`, and existing tasks are checked for the edition URL first.
- Alerts are for Bob (Raghav relays). Nothing contacts Nadeem.
  - `data/alerts.jsonl` holds one JSON line per alert: `id, at, level (critical|error|warning), source, date,
    message, for: "bob", ack`.
  - `data/status.json` holds the last run's step results, armed, the next run times, the last commit 3 and the
    unacknowledged count.
  - Messages are scrubbed of tokens and URLs with `?t=`. Read them with `readout alerts`; acknowledge with `--ack`.
- Sunday: the report card (Mon–Sat scores from the DB), a mega-quiz with one question per word of the week (one model
  call, validated, with a deterministic fallback) and a cover from OpenAI `gpt-image-2` (low quality, webp, about
  60 KB). The cover prompt contains only public tech terms. It is cached in `data/covers/` by prompt hash, so it is
  never paid for twice (about $0.01–0.02 a week).
