# Restructure plan (locked 2026-12-17)

Approved by Nadeem. The 5 phases run back to back without approval stops. Each phase has a gate:
its tests and checks must pass before the next phase starts.

## Decisions (from Nadeem)
| Topic | Decision |
|---|---|
| Stack | `backend/` Python + FastAPI (JSON API only); `frontend/` Next.js (App Router, TypeScript) |
| Content | ONE shared edition per day for all users, written **generically**: no Nadeem name/personal details in generated text |
| Sign-in | **Any Google account** (open sign-up); every user gets their own space |
| Per-user data | answers, scores, streaks, badges, profile; each query scoped to the signed-in user |
| Owner-only (for now) | Todoist Reading Task, public score commits, Lafzi word-bank spaced repetition. The data model has `user_id` so they can become per-user later |
| Wishes | **Owner only**: the wish box is hidden for other users |
| Usage caps | Daily per-user caps (other users): 3 recordings, 10 graded answers, 50 on-demand audio clips; owner uncapped; global daily spend alarm (alerts) |
| Profile | Editable display name + unique @username (default from Google); avatar from Google; email read-only |
| Live site | Old systemd app keeps serving :8410 until Phase 5; then Docker takes :8410; old unit kept as a one-command rollback |
| Git | Branch `restructure`, pushed; merged into `main` only after Phase 5 is live |

## Decisions I made (defaults, no further questions)
- **Owner** = the email in `READOUT_OWNER_EMAIL` (default: the current allowlist email). Existing responses, streaks and score history migrate to the owner's user row.
- **Ports:** only `127.0.0.1:8410` is published (Next.js). Next.js proxies `/api/*` and `/auth/*` to the backend inside Docker. Same Cloudflare Tunnel.
- **Audio server** stays on the host (`127.0.0.1:8430`), reached from containers via `host.docker.internal`.
- **Nightly job:** the same systemd timer runs `docker compose run --rm backend readout daily`.
- **Database:** the same DigitalOcean Postgres (secrets from GSM/env as today). SQLite stays for tests.
- **Generated files:** a shared volume for `data/` (audio, covers, caches, alerts). Edition audio is served by the backend at `/media/...`.
- **Unchanged rules:** Phonon-only voice; `whisper-1` + filler prompt; no editions, answers or word bank in git; `public/` privacy check.

## Phases and gates
1. **Backend split:** move to `backend/`; JSON API for everything the page needs (edition, state, answers, speak, glossary, profile, media). Gate: all existing tests + new API tests pass; the old site still works.
2. **Multi-user:** `users` table, `user_id` on per-user tables, migration of the owner's data, open sign-up, profile API, caps, owner-only features, generic generation prompt. Gate: isolation tests (user A can't read or write user B), migration tested on a copy of the real data.
3. **Next.js frontend:** every section rebuilt with the same look and behaviour, plus login and profile pages. Gate: build passes; real-browser test of each section on phone and desktop with two users.
4. **Docker:** ARM images (backend with ffmpeg + ptts), compose, health checks, volumes, nightly job container. Gate: the full stack runs on a test port and passes the browser test; the nightly job dry-run works.
5. **Cutover:** Docker on :8410, old units stopped (rollback documented), live checks through read.devnadeem.com, docs updated, branch merged into main. Gate: live site healthy, owner history intact, nightly dry-run OK.

## Phase notes
- **P1 done:** `backend/` + JSON API (`/api/editions`, `/api/editions/{date}`, `/media/...`).
- **P2 done:** migration `0006_users` (users, user_id on responses/streaks/words/word_reviews/wishes,
  `user_usage`), owner backfill on every migrate (`users.ensure_owner`). Open sign-up is
  `auth.open_signup` (env `READOUT_OPEN_SIGNUP=0` brings back the allowlist). Caps are in
  `users.daily_caps`. The spend alarm (`users.spend_alert_usd`) writes a Bob alert once a day. The
  edition payload drops the owner's masthead numbers and Sunday report; `/api/state` returns the
  signed-in user's own `streak` and `week`. Tests now default to a private SQLite DB (never the real one).
  Migration verified on a pg_dump copy of the real DB (Postgres 18): counts unchanged, 0 rows without an owner.

### P3 (Next.js frontend) — done
- `frontend/`: Next 16 App Router. Pages `/` (archive), `/e/[date]` (edition), `/profile`. `/login` and `/auth/*` stay on
  the backend (hardened OAuth flow); its text now says any Google account works when open sign-up is on.
- Edition is a client tree under `EditionProvider` (`components/edition/context.tsx`): progress from `/api/state`,
  localStorage only for sample editions, retries + "Not saved" note, load-failure banner.
- Voice (`lib/voice.ts`): Phonon pre-built clips from `/media`, otherwise `/api/speak`. Never browser TTS.
- SVG art is generated from the Jinja partials: `backend/scripts/export_art.py` -> `art.generated.ts` (single source).
- three.js scenes: `frontend/src/tech3d/*`, dynamically imported when the Tech card nears the screen.
- `/api/editions` now also returns `word`, `term`, `sunday` for the archive cards.
- Gate: `npm run build` OK; Playwright (phone + desktop, owner + new guest, copy DB) all checks pass; 233 backend tests.

### P4 (Docker) — done
- `compose.yaml`: `gateway` (Caddy, 127.0.0.1:8410) -> `web` (Next standalone, :8440) and `api` (FastAPI, :8441).
  Host networking with loopback binds only, so the containers reach the Phonon audio server on 127.0.0.1:8430 as
  "local" (no token) and nothing listens publicly. Read-only root filesystems, no-new-privileges, uid 1001.
- Secrets: `deploy/docker/secrets-env.sh` writes a mode-600 env file on tmpfs (`/run/user/1001/readout/`) from
  backend/.env + GSM via gcloud. Same session-key sources as before, so existing sign-ins stay valid.
- `READOUT_LEGACY_SITE=0` in Docker: no rendered `site/` mount; `/assets` (sign-in page CSS) served from `static/`.
- Deviation from the plan: the nightly job stays on the host (`backend/.venv`, `readout-daily.service`), not
  `docker compose run`: it needs the Phonon model cache, the git checkout with the pre-push hook and gcloud. The API
  container mounts the same `backend/data`.
- `deploy/systemd/readout-docker.service` (user unit, Conflicts=readout.service for one-command rollback).
- Gate: full stack on test ports (8450-8452) with the copy DB passed the same Playwright run (0 fails); Phonon
  on-demand 200, cross-origin POST 403, anonymous media -> login, `/e/<date>/` 308; nightly `--dry-run` OK.
