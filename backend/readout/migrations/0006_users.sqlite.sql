-- 0006 (restructure Phase 2): multi-user. See the postgres twin for notes. SQLite can't drop the
-- UNIQUE (day) on streaks, so that table is rebuilt.

CREATE TABLE users (
  id         {{PK}},
  email      TEXT NOT NULL UNIQUE,
  name       TEXT,
  username   TEXT UNIQUE,
  avatar     TEXT,
  is_owner   INTEGER NOT NULL DEFAULT 0 CHECK (is_owner IN (0, 1)),
  created_at {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_seen  {{TS}}
);

ALTER TABLE responses ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;
DROP INDEX ux_responses_item;
CREATE UNIQUE INDEX ux_responses_user_item ON responses (user_id, item_id);
CREATE INDEX idx_responses_user_edition ON responses (user_id, edition_id);

CREATE TABLE streaks_new (
  id             {{PK}},
  day            DATE NOT NULL,
  edition_id     BIGINT REFERENCES editions (id) ON DELETE SET NULL,
  completed      INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
  score          REAL,
  max_score      REAL,
  current_streak INTEGER NOT NULL DEFAULT 0,
  best_streak    INTEGER NOT NULL DEFAULT 0,
  badges         {{JSON}},
  completed_at   {{TS}},
  summary        {{JSON}},
  user_id        BIGINT REFERENCES users (id) ON DELETE CASCADE
);
INSERT INTO streaks_new (id, day, edition_id, completed, score, max_score, current_streak, best_streak, badges,
                         completed_at, summary)
  SELECT id, day, edition_id, completed, score, max_score, current_streak, best_streak, badges, completed_at, summary
  FROM streaks;
DROP TABLE streaks;
ALTER TABLE streaks_new RENAME TO streaks;
CREATE UNIQUE INDEX ux_streaks_user_day ON streaks (user_id, day);

ALTER TABLE words ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE word_reviews ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE wishes ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;

CREATE TABLE user_usage (
  user_id BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  day     DATE NOT NULL,
  kind    TEXT NOT NULL,
  n       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day, kind)
);
