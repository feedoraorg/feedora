-- Topics start at 0.25 (architecture §10.3): every topic is retagged once,
-- and its examples set its threshold again.
UPDATE topics SET prototype = NULL, threshold = 0.25;
