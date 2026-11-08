-- Core Web Vitals are no longer measured on the user's devices: the lab checks
-- in CI cover them. Dropping the table also drops its index.
DROP TABLE web_vitals;
