-- 0008 (replan stage 3): each user's own revision list. It keeps its own copy of the meaning and sentences, so it
-- still works after the content is deleted. Spaced repetition: missed +1 day, close +3, correct +7 -> +14 -> +30.

CREATE TABLE revision (
  id            {{PK}},
  user_id       BIGINT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  word          TEXT NOT NULL,
  meaning       TEXT NOT NULL,
  help_meaning  TEXT,
  example       TEXT,
  example2      TEXT,
  stage         INTEGER NOT NULL DEFAULT 0 CHECK (stage BETWEEN 0 AND 3),
  due_date      DATE NOT NULL,
  added_on      DATE NOT NULL,
  last_seen     DATE,
  last_result   TEXT CHECK (last_result IN ('missed', 'close', 'correct')),
  times_seen    INTEGER NOT NULL DEFAULT 0,
  times_correct INTEGER NOT NULL DEFAULT 0,
  UNIQUE (user_id, word)
);
CREATE INDEX idx_revision_due ON revision (user_id, due_date);

-- The word bank goes into its owner's private list, schedule included.
INSERT INTO revision (user_id, word, meaning, help_meaning, example, stage, due_date, added_on, last_seen,
                      last_result, times_seen, times_correct)
  SELECT user_id, word, meaning, hinglish_hint, example, stage, COALESCE(due_date, CURRENT_DATE),
         COALESCE(added_on, CURRENT_DATE), last_seen, last_result, times_seen, times_correct
  FROM words
  WHERE kind = 'english' AND user_id IS NOT NULL AND LENGTH(TRIM(COALESCE(meaning, ''))) > 0;

ALTER TABLE content_answers ADD COLUMN result TEXT CHECK (result IN ('missed', 'close', 'correct'));
