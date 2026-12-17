-- 0002: Curiosity Inbox ("jaanna hai" backlog). See Plan.md › Curiosity Inbox.
-- Picker (P2): status='queued' AND added_at < today's edition day; priority high first, then oldest.

CREATE TABLE wishes (
  id              {{PK}},
  text            TEXT NOT NULL CHECK (length(trim(text)) > 0),
  source          TEXT NOT NULL DEFAULT 'edition' CHECK (source IN ('edition', 'bob', 'todoist', 'manual')),
  added_at        {{TS}} NOT NULL DEFAULT CURRENT_TIMESTAMP,
  priority        TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal', 'high')),
  status          TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'used')),
  used_in_edition BIGINT REFERENCES editions (id) ON DELETE SET NULL
);
CREATE INDEX idx_wishes_queue ON wishes (status, priority, added_at);
