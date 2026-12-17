-- 0006 (restructure Phase 2): multi-user. Every answer, streak and usage counter belongs to a user.
-- Existing rows have user_id NULL here; users.ensure_owner() (run right after migrating) creates the
-- owner's row and moves them to it. Word bank and wishes get user_id too (owner-only for now).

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

ALTER TABLE streaks ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE streaks DROP CONSTRAINT streaks_day_key;
CREATE UNIQUE INDEX ux_streaks_user_day ON streaks (user_id, day);

ALTER TABLE words ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE word_reviews ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;
ALTER TABLE wishes ADD COLUMN user_id BIGINT REFERENCES users (id) ON DELETE CASCADE;

-- Daily per-user counters for the usage caps (recordings, graded answers, on-demand audio).
CREATE TABLE user_usage (
  user_id BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  day     DATE NOT NULL,
  kind    TEXT NOT NULL,
  n       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, day, kind)
);
