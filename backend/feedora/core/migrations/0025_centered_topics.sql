-- Topics match on centered cosines from a start of 0.15 (architecture §10.3):
-- every topic is retagged once, and its examples set its threshold again.
UPDATE topics SET prototype = NULL, threshold = 0.15;
