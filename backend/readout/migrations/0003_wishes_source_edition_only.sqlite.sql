-- 0003: wishes come in ONLY via the edition's "Kuch naya jaanna hai?" box (POST /api/wish).
-- SQLite can't alter a CHECK constraint, so rebuild the table (nothing references wishes).
CREATE TABLE wishes_new (
  id              {{PK}},
  text            TEXT NOT NULL CHECK (length(trim(text)) > 0),
  source          TEXT NOT NULL DEFAULT 'edition' CHECK (source IN ('edition')),
  added_at        {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  priority        TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal', 'high')),
  status          TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'used')),
  used_in_edition BIGINT REFERENCES editions (id) ON DELETE SET NULL
);
INSERT INTO wishes_new (id, text, source, added_at, priority, status, used_in_edition)
  SELECT id, text, 'edition', added_at, priority, status, used_in_edition FROM wishes;
DROP TABLE wishes;
ALTER TABLE wishes_new RENAME TO wishes;
CREATE INDEX idx_wishes_queue ON wishes (status, priority, added_at);
