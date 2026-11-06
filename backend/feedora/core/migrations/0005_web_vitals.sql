-- Core Web Vitals measured on the user's devices (vitals/routes.py): one row per
-- metric and page view. value is in milliseconds for LCP and INP, unitless for
-- CLS. Housekeeping deletes the rows older than 90 days.
CREATE TABLE web_vitals (
    id INTEGER PRIMARY KEY,
    metric TEXT NOT NULL CHECK (metric IN ('LCP', 'INP', 'CLS')),
    value REAL NOT NULL CHECK (value >= 0),
    device TEXT NOT NULL CHECK (device IN ('phone', 'desktop')),
    page TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

-- The System page reads the last 28 days, the purge what is older.
CREATE INDEX web_vitals_created_at ON web_vitals (created_at);
