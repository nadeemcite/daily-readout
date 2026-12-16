-- 0003: wishes come in ONLY via the edition's "Kuch naya jaanna hai?" box (POST /api/wish).
-- Drop 'bob', 'todoist' and 'manual' from wishes.source.
UPDATE wishes SET source = 'edition' WHERE source <> 'edition';
ALTER TABLE wishes DROP CONSTRAINT wishes_source_check;
ALTER TABLE wishes ADD CONSTRAINT wishes_source_check CHECK (source IN ('edition'));
