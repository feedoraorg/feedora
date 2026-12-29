---
title: Supported sites and their limits
weight: 8
---

# Supported sites and their limits

A source is an address you paste in Add source. Most sites are read through their feed. A few are read in their own way, and these depend on the site keeping what Feedora reads. **Supported sites**, under the address in Add source, lists them all.

## Any site

### Feeds and podcasts

Any RSS, Atom or JSON feed, or a page that links to one. Paste the address of a site and Feedora finds its feed, and asks which one when there are several. A podcast's episodes play in the reader.

A feed on your local network can't be added.

### Pages without a feed

A page that lists articles. An AI model writes the reading rules once and you check them. Later visits use no AI. It needs an AI provider, set up in Settings › AI.

The rules stop finding articles when the page's layout changes. Feedora then says so, and Analyze again writes new ones.

## Read directly

### YouTube

A channel (`youtube.com/@name`, `/channel/…`) or a playlist, through its own feed: the 15 newest videos. A single video is no source, but can be saved as an article.

Videos come with their transcript when YouTube has captions. YouTube offers no official way to read them, so this can stop working.

### Hacker News

`news.ycombinator.com`, its `/newest`, `/show`, `/ask` and `/best` pages, and a search on `hn.algolia.com`, through Algolia's search. Each fetch brings up to 50 stories: the newest of `/newest`, `/show` and `/ask`, the top ones of the front page and of `/best`.

A discussion is no source: save it as an article instead. Other Hacker News pages, such as `/jobs` or a user's page, are refused.

### Google News

A page of a topic, a search or the home page, through its own feed. It gives headlines, not articles: Open original leads to the publisher.

### GitHub

A repository, whose releases, tags or commits you pick, or a user's public activity, through GitHub's own feeds.

### Other sites with known feeds

These pages link to no feed, but their site keeps one that Feedora knows:

- an arXiv category (`arxiv.org/list/cs.AI/recent`)
- a Stack Exchange tag (`stackoverflow.com/questions/tagged/python`)
- a Medium tag (`medium.com/tag/science`)
- a Steam game (`store.steampowered.com/app/…`)
- a Lemmy community or a Discourse category (`/c/…`)

## Pages that need the signed-in browser

Any page that asks you to sign in, refuses feed readers or loads its articles with JavaScript can be read through the optional [signed-in browser](signed-in-browser.md). Many sites forbid reading them with a program: [check the site's terms](signed-in-browser.md#terms-of-the-sites) first.

## X, Facebook and Reddit

What these sites show, and what they ask for, can change at any time. Their terms forbid reading them with a program without permission: [check them first](signed-in-browser.md#terms-of-the-sites).

### X

An account: `x.com/name` or `twitter.com/name`. A single post is no source.

Only the latest posts are read, so some can be missed. Reposts and replies never show.

### Facebook

A Page or a professional profile: `facebook.com/name`. A group, a personal profile or a single post is no source.

Only the latest posts are read, so some can be missed. A post opens the Page, and its images stop loading after a few days.

### Reddit

A subreddit or a user's page. It needs an AI provider.

## Your mailbox

Newsletters filed in a folder of a mailbox you already have: see [Email newsletters](email-newsletters.md).

## When a site stops working

A site can change its pages at any time. When it does, the source says what failed, and a later Feedora version follows the change.

A site that can no longer be read, or may no longer be, is turned off in a release: its addresses are refused, and its sources say "Turned off in this version" and keep their articles.
