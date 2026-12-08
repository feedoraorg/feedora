-- A source on a platform shows the platform's own icon, not the account's or
-- Page's picture nor the kind's drawn logo (architecture §7.4): those sources
-- drop the icon they have and are searched again at once.

UPDATE sources SET icon = NULL, icon_type = NULL, icon_fetched_at = NULL
WHERE kind IN ('hn', 'youtube', 'x', 'facebook')
   OR (kind IN ('rss', 'web') AND (
          url LIKE '%://reddit.com/%'
       OR url LIKE '%://www.reddit.com/%'
       OR url LIKE '%://old.reddit.com/%'
       OR url LIKE '%://new.reddit.com/%'
       OR url LIKE '%://np.reddit.com/%'));
