-- 0004 (P2): word-bank fields, review history, LLM call log.

ALTER TABLE words ADD COLUMN example TEXT;
ALTER TABLE words ADD COLUMN added_on DATE;
ALTER TABLE words ADD COLUMN draft INTEGER NOT NULL DEFAULT 0 CHECK (draft IN (0, 1));

-- One row per review/teaching event. Seeded once from Lafzi's review-log.md (source 'lafzi');
-- after that Readout writes its own (source 'readout'). ext_ref makes the import idempotent.
CREATE TABLE word_reviews (
  id          {{PK}},
  word_id     BIGINT NOT NULL REFERENCES words (id) ON DELETE CASCADE,
  reviewed_on DATE NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('taught', 'review')),
  result      TEXT CHECK (result IN ('missed', 'close', 'correct')),
  source      TEXT NOT NULL CHECK (source IN ('lafzi', 'readout')),
  ext_ref     TEXT NOT NULL,
  note        TEXT,
  created_at  {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (source, ext_ref, word_id)
);
CREATE INDEX idx_word_reviews_word ON word_reviews (word_id, reviewed_on);

-- Every model call: tokens + estimated cost (prices in config.yaml). No prompts or outputs stored.
CREATE TABLE llm_calls (
  id                {{PK}},
  called_at         {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  edition_date      DATE,
  purpose           TEXT NOT NULL,
  model             TEXT NOT NULL,
  prompt_tokens     INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd          REAL NOT NULL DEFAULT 0,
  cached            INTEGER NOT NULL DEFAULT 0 CHECK (cached IN (0, 1)),
  ok                INTEGER NOT NULL DEFAULT 1 CHECK (ok IN (0, 1)),
  error             TEXT,
  duration_ms       INTEGER
);
CREATE INDEX idx_llm_calls_date ON llm_calls (edition_date);
