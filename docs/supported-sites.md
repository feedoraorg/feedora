---
title: Supported sites and their limits
weight: 8
---

# Supported sites and their limits

Most sites are read through their feed. A few are read in their own way, and these depend on the site keeping what Feedora reads:

| Site | How Feedora reads it | Limits |
|---|---|---|
| Hacker News | Algolia's search and items API | The newest 50 stories of a page at each fetch |
| YouTube | The channel's or playlist's feed | The 15 newest videos, with their transcripts when YouTube has captions (best effort: YouTube offers no official way) |
| Google News, GitHub | Their own feeds, found from the page's address | Google News gives headlines, not articles |
| X | The account's public page, signed out; best effort | Its pinned post and newest posts only (5), so posts between two fetches can be missed; no reposts or replies |
| Facebook | The Page Plugin Facebook offers to sites, signed out; best effort | A Page's 5 latest posts, so posts between two fetches can be missed; no link to a single post; images stop loading after a few days; no groups or personal profiles |
| Reddit | The signed-in browser | Summarizing a discussion needs a Reddit sign-in there |
| Email newsletters | A folder of your mailbox, over IMAP with TLS, read only | See [Email newsletters](email-newsletters.md) |
| Pages without a feed | Rules an AI model writes once | They stop finding articles when the page's layout changes; Feedora then says so |

A site can change what it serves at any time. When it does, the source says what failed, and a later Feedora version follows the change. A site that can no longer be read, or may no longer be, is turned off in a release: its addresses are refused, and its sources say "Turned off in this version" and keep their articles. To check these sites at once (Reddit, which needs the signed-in browser, and pages without a feed aside), from the host:

```sh
docker exec -it feedora feedora check-sites
```

It prints one line per site, `ok` or what went wrong, and needs network access.
