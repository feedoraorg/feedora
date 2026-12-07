-- The theme and reader size are kept on each device, which already held a
-- copy of them (architecture §6): the server never read them. Their stored
-- values go.

DELETE FROM settings WHERE key IN ('theme', 'reader_size');
