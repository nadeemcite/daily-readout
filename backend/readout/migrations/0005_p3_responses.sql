-- 0005 (P3): one stored answer per edition item (upserted), response timestamps, submit summary.

CREATE UNIQUE INDEX ux_responses_item ON responses (item_id);
ALTER TABLE responses ADD COLUMN updated_at {{TS}};
-- Score summary of a submitted edition (numbers + badges only, never raw answers).
ALTER TABLE streaks ADD COLUMN summary {{JSON}};
