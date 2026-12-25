# Daily Reader — workflow

## Daily pipeline

```mermaid
flowchart TD
  timer[21:00 local timer] --> pick[pick due words · tech word · interview Q]
  pick --> llm{Ollama Cloud<br/>strict JSON}
  llm -->|invalid, 3 tries| lite[lite edition fallback]
  llm -->|valid| puzzles[puzzles built in code]
  lite --> puzzles
  puzzles --> db[(Postgres)]
  puzzles --> audio[Phonon audio on disk]
  db --> api[FastAPI] --> web[Next.js pages]
  audio --> api
  web -->|answers| api --> grade[grading · streak · spaced repetition] --> db
  db -. next day's due list .-> pick
  db --> backup[daily pg_dump, 14 kept]
```

## Data model

```mermaid
erDiagram
  editions ||--o{ items : contains
  editions ||--o{ responses : receives
  items ||--o{ responses : answered_by
  words ||--o{ items : featured_in
  editions ||--o| streaks : counts_for
  editions ||--o{ wishes : uses
  editions { int id PK; date edition_date; int edition_no; text kind; text status; json content }
  items { int id PK; int edition_id FK; text section; int position; text kind; int word_id FK; json payload; real max_score }
  responses { int id PK; int edition_id FK; int item_id FK; json answer; real score; text result; text feedback }
  words { int id PK; text word; text kind; int stage; int interval_days; date due_date; text last_result }
  wishes { int id PK; text text; text source; ts added_at; text priority; text status; int used_in_edition FK }
  streaks { int id PK; date day; int completed; real score; int current_streak; int best_streak; json badges }
```

### Categories (migration 0007, not shown on the site yet)

```mermaid
erDiagram
  users ||--o{ user_categories : has_on
  users ||--o{ content_answers : gives
  daily_content ||--o{ content_help : explained_by
  daily_content ||--o{ content_answers : receives
  users { int id PK; text help_lang }
  user_categories { int user_id PK; text category PK }
  daily_content { int id PK; date day; text category; json content; text model; int spare }
  content_help { int id PK; int content_id FK; text lang; json help; text model }
  content_answers { int id PK; int user_id FK; int content_id FK; text part; json answer; real score; real max_score }
  content_spares { int id PK; text category; text topic; json content; text model }
  content_history { date day PK; text category PK; text topic; text title }
```

Content is made once in English per day and category. Help is made only for languages in use.
No rows in `user_categories` = the default set. `help_lang` NULL = not asked yet.
After the edition, the nightly job makes the categories one by one: writer → checks in code →
AI editor → (rewrite, or a spare if every model fails) → help (also read by the editor) → audio.

## Curiosity Inbox
Wishes enter only through the edition's "Kuch naya jaanna hai?" box (POST `/api/wish`, P3). `wishes.source` allows only `edition` (migration 0003); there is no other import.

## Spaced repetition (Lafzi rules)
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
