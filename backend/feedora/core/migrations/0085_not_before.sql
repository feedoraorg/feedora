-- When a source's site allows its next fetch at the earliest: the `Retry-After`
-- or `max-age` of its last answer, NULL without one. The next fetch's own time
-- can't tell it from the interval (sources/fetching.py).
ALTER TABLE sources ADD COLUMN not_before TEXT;
