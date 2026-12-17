-- 0001: core tables. Portable SQL + {{PK}}/{{JSON}}/{{TS}} placeholders (see readout/db.py).
-- Dates are ISO 'YYYY-MM-DD' strings stored in DATE columns (TEXT affinity on SQLite).

CREATE TABLE editions (
  id            {{PK}},
  edition_date  DATE NOT NULL UNIQUE,
  edition_no    INTEGER NOT NULL UNIQUE,
  kind          TEXT NOT NULL DEFAULT 'regular' CHECK (kind IN ('regular', 'lite', 'sunday')),
  status        TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'failed')),
  content       {{JSON}} NOT NULL,
  content_model TEXT,
  link_token_hash TEXT,
  created_at    {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  published_at  {{TS}}
);

CREATE TABLE words (
  id            {{PK}},
  word          TEXT NOT NULL,
  lang          TEXT NOT NULL DEFAULT 'en',
  kind          TEXT NOT NULL DEFAULT 'english' CHECK (kind IN ('english', 'tech')),
  meaning       TEXT,
  hinglish_hint TEXT,
  source        TEXT NOT NULL DEFAULT 'new' CHECK (source IN ('lafzi', 'new', 'manual')),
  -- spaced repetition (Lafzi rules): missed +1d, close +3d, correct +7 -> +14 -> +30
  stage         INTEGER NOT NULL DEFAULT 0 CHECK (stage BETWEEN 0 AND 3),
  interval_days INTEGER NOT NULL DEFAULT 0,
  due_date      DATE,
  last_seen     DATE,
  last_result   TEXT CHECK (last_result IN ('missed', 'close', 'correct')),
  times_seen    INTEGER NOT NULL DEFAULT 0,
  times_correct INTEGER NOT NULL DEFAULT 0,
  created_at    {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at    {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (word, kind)
);
CREATE INDEX idx_words_due ON words (due_date);

CREATE TABLE items (
  id          {{PK}},
  edition_id  BIGINT NOT NULL REFERENCES editions (id) ON DELETE CASCADE,
  section     TEXT NOT NULL CHECK (section IN (
                'masthead', 'word_wall', 'tech_word', 'interview', 'read_aloud',
                'puzzle', 'comic', 'flashback', 'submit', 'sunday')),
  position    INTEGER NOT NULL DEFAULT 0,
  kind        TEXT NOT NULL,
  word_id     BIGINT REFERENCES words (id) ON DELETE SET NULL,
  payload     {{JSON}} NOT NULL,
  max_score   REAL NOT NULL DEFAULT 0,
  UNIQUE (edition_id, section, position)
);
CREATE INDEX idx_items_edition ON items (edition_id);

CREATE TABLE responses (
  id           {{PK}},
  edition_id   BIGINT NOT NULL REFERENCES editions (id) ON DELETE CASCADE,
  item_id      BIGINT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
  answer       {{JSON}} NOT NULL,
  score        REAL,
  max_score    REAL,
  result       TEXT CHECK (result IN ('missed', 'close', 'correct')),
  feedback     TEXT,
  grader_model TEXT,
  created_at   {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_responses_edition ON responses (edition_id);
CREATE INDEX idx_responses_item ON responses (item_id);

CREATE TABLE streaks (
  id             {{PK}},
  day            DATE NOT NULL UNIQUE,
  edition_id     BIGINT REFERENCES editions (id) ON DELETE SET NULL,
  completed      INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
  score          REAL,
  max_score      REAL,
  current_streak INTEGER NOT NULL DEFAULT 0,
  best_streak    INTEGER NOT NULL DEFAULT 0,
  badges         {{JSON}},
  completed_at   {{TS}}
);
