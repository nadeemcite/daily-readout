-- 0007 (replan stage 2): content per category instead of one fixed page.

-- One row per category per day, in English, shared by every user who has the category on.
CREATE TABLE daily_content (
  id         {{PK}},
  day        DATE NOT NULL,
  category   TEXT NOT NULL,
  content    {{JSON}} NOT NULL,
  model      TEXT,
  spare      INTEGER NOT NULL DEFAULT 0 CHECK (spare IN (0, 1)),
  created_at {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (day, category)
);

-- Help in the reader's language, made separately and only for the languages in use.
CREATE TABLE content_help (
  id         {{PK}},
  content_id BIGINT NOT NULL REFERENCES daily_content (id) ON DELETE CASCADE,
  lang       TEXT NOT NULL CHECK (lang IN ('hinglish', 'hindi', 'thai')),
  help       {{JSON}} NOT NULL,
  model      TEXT,
  created_at {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (content_id, lang)
);

-- Made ahead of time; used on a night when every model fails for that category.
CREATE TABLE content_spares (
  id         {{PK}},
  category   TEXT NOT NULL,
  topic      TEXT NOT NULL,
  content    {{JSON}} NOT NULL,
  model      TEXT,
  created_at {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_content_spares_category ON content_spares (category);

-- Used words, themes and titles. Outlives the content, so nothing repeats too soon.
CREATE TABLE content_history (
  day      DATE NOT NULL,
  category TEXT NOT NULL,
  topic    TEXT NOT NULL,
  title    TEXT,
  PRIMARY KEY (day, category)
);

CREATE TABLE content_answers (
  id           {{PK}},
  user_id      BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  content_id   BIGINT NOT NULL REFERENCES daily_content (id) ON DELETE CASCADE,
  part         TEXT NOT NULL,
  answer       {{JSON}} NOT NULL,
  score        REAL,
  max_score    REAL,
  feedback     TEXT,
  grader_model TEXT,
  created_at   {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, content_id, part)
);
CREATE INDEX idx_content_answers_content ON content_answers (content_id);

-- NULL = not asked yet, 'none' = English only.
ALTER TABLE users ADD COLUMN help_lang TEXT CHECK (help_lang IN ('none', 'hinglish', 'hindi', 'thai'));

-- The categories a user has on. No rows = the default set.
CREATE TABLE user_categories (
  user_id  BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  category TEXT NOT NULL,
  PRIMARY KEY (user_id, category)
);
