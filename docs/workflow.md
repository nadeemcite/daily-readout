# Daily Readout — workflow

## Daily pipeline

```mermaid
flowchart TD
  subgraph Evening["Evening (cron 21:00 local: Asia/Bangkok → Asia/Kolkata after 2026-12-20)"]
    cron[cron] --> gen[generator.py]
    gen --> pick[pick due words · tech word · interview Q<br/>spaced repetition from DB]
    pick --> llm{Ollama Cloud<br/>strict JSON}
    llm -->|valid| validate[pydantic schema check]
    llm -->|invalid| retry[retry with other model, 3 tries in all] --> validate2{valid?}
    validate2 -->|no| lite[lite edition fallback]
    validate2 -->|yes| validate
    validate --> puzzles[deterministic puzzles<br/>word search · quiz · spot-the-word]
    lite --> puzzles
    puzzles --> render[Jinja2 render + SVG/canvas/three.js<br/>Manim clips]
    render --> site["static site /e/YYYY-MM-DD/"]
    render --> c1[commit 1: content] --> c2[commit 2: assets] --> push[push to GitHub]
    render --> todo["Todoist: '📰 Reading Task'<br/>due 01:30 next day, label reading"]
  end

  subgraph Reading["Night (Nadeem reads)"]
    user((Nadeem)) -->|secret link token| site
    site --> api[FastAPI /api/response]
    api --> grade[grading model<br/>sentence · interview · read-aloud STT]
    grade --> db[(Postgres readout<br/>SQLite locally)]
    api --> db
    api --> streak[streaks + badges]
    streak --> c3[commit 3: score summary only]
  end

  db -. next day's due list .-> pick
  gen -. failure .-> alert[alert Bob → Raghav → Nadeem]
  push -. failure .-> alert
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

## Curiosity Inbox
Wishes enter only through the edition's "Kuch naya jaanna hai?" box (POST `/api/wish`, P3). `wishes.source` allows only `edition` (migration 0003); there is no Todoist import for wishes.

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
- Todoist token: secret `todist_api_key` (sic) → `READOUT_TODOIST_TOKEN`.
- Preview: `python -m readout serve` → http://127.0.0.1:8410/
