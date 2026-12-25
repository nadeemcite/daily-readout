-- 0009 (replan stage 4): the Curiosity Inbox, for every user. One question is answered per user and night (inbox.py).

CREATE TABLE questions (
  id          {{PK}},
  user_id     BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  text        TEXT NOT NULL,
  status      TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'answered', 'declined')),
  tries       INTEGER NOT NULL DEFAULT 0,
  answer_day  DATE,
  content     {{JSON}},
  help        {{JSON}},
  help_lang   TEXT,
  model       TEXT,
  created_at  {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (user_id, answer_day)
);
CREATE INDEX idx_questions_status ON questions (status, id);
