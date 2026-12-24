-- The fingerprint is computed another way (architecture §10.1). The built-in
-- model's files are pinned, so its value before and now are both known: its
-- vectors are kept. Another model's own value is left, and asks for a reset.
UPDATE settings
SET value_json = '"b8650c3074017a5b337046311e5d38920fddb297111ebfabd075c632f6f788ac"'
WHERE user_id IS NULL AND key = 'embedding_fingerprint'
    AND value_json = '"edf4f9d4bf79ee3fdfb146f4793e87e9c65f4856ef607af1df9764aba593aeee"';

-- The threshold every topic started from until now.
INSERT INTO settings (user_id, key, value_json)
SELECT NULL, 'topic_threshold', '0.25' WHERE EXISTS (SELECT 1 FROM topics);
