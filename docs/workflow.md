# Daily Reader — workflow

## Daily pipeline

```mermaid
flowchart TD
  timer["13:00 UTC, before the day starts in Japan"] --> next[next category someone has on]
  next --> writer[model writes in English] --> checks{checks in code<br/>+ AI editor}
  checks -->|weak| writer
  checks -->|every model failed| spare[ready-made spare]
  checks -->|good| help[help per language in use]
  spare --> help --> audio[Phonon audio on disk]
  help --> db[(Postgres)]
  audio --> next
  next -->|all done| clean[delete content older than 14 days]
  db --> api["FastAPI: shows a day when it starts<br/>in the reader's timezone"] --> web[Next.js pages]
  audio --> api
  web -->|answers| api --> grade[score · streak · word list] --> db
  db --> backup[daily pg_dump, 14 kept]
```

## Data model

```mermaid
erDiagram
  users ||--o{ user_categories : has_on
  users ||--o{ content_answers : gives
  daily_content ||--o{ content_help : explained_by
  daily_content ||--o{ content_answers : receives
  users ||--o{ streaks : has
  users ||--o{ revision : learns
  users { int id PK; text help_lang }
  user_categories { int user_id PK; text category PK }
  daily_content { int id PK; date day; text category; json content; text model; int spare }
  content_help { int id PK; int content_id FK; text lang; json help; text model }
  content_answers { int id PK; int user_id FK; int content_id FK; text part; json answer; real score; real max_score; text result }
  streaks { int id PK; int user_id FK; date day; int completed; real score; real max_score; int current_streak; int best_streak; json summary }
  revision { int id PK; int user_id FK; text word; text meaning; text help_meaning; int stage; date due_date; date last_seen; text last_result }
  content_spares { int id PK; text category; text topic; json content; text model }
  content_history { date day PK; text category PK; text topic; text title }
```

Content is made once in English per day and category. Help is made only for languages in use.
No rows in `user_categories` = the default set. `help_lang` NULL = not asked yet.
`streaks.summary.categories` keeps what the day was scored on, so a later change of categories never alters a past score.
The categories added from the profile take the least used subject from their own list (`content_history.topic`), not the word of the day.
`questions` (user_id, text, status waiting/answered/declined, answer_day, content, help): the Curiosity Inbox, one answer per user and night.
The old edition tables (`editions`, `items`, `responses`, `wishes`) are only read by the cleanup, which keeps their topics.

## Word revision
missed → +1 day (stage reset) · close → +3 days · correct → +7, then +14, then +30.

## Secrets
Resolved by `readout/secrets.py`: env var (`READOUT_*`) first, then Google Secret Manager
`projects/$READOUT_GCP_PROJECT/secrets/<name>/versions/latest`. Names live in `config.yaml`;
values are never committed, logged or printed. `python -m readout secrets` shows only the source.

## Local dev
- DB: DigitalOcean Postgres `readout` (sslmode=verify-full). `scripts/deploy_env.sh` builds the URL
  from `digital_ocean_db_*` secrets, stores it as secret `readout_db_url`, writes the CA cert to
  `~/.config/readout/do-ca.crt` (600) and a gitignored 600 `.env`. At runtime the app reads
  `READOUT_DB_URL` (env/.env) or Secret Manager; with neither it falls back to SQLite `data/readout.sqlite3`.
- Preview: `python -m readout serve` → http://127.0.0.1:8410/

## How the cards are placed

Phone: one column in reading order. From 900px: `frontend/src/lib/layout.ts` measures the real height of the reader's cards and
splits them into two columns that end on about the same line, for any set of cards. Puzzles, tech word and comic always take the
full width; one or two others may, and one column may be wider (7:5), when that fits better. `components/day/Board.tsx` applies it.
Opening help or answering moves the cards below, but no card changes its column.
