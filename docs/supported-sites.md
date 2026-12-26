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

A discussion is no source: save it as an article instead.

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

## Best effort

X and Facebook offer no feed. Feedora reads what they show to visitors without an account, and either can change it at any time.

### X

An account: `x.com/name` or `twitter.com/name`. A single post is no source.

Since December 2026, X's page loads its posts with scripts, so Feedora reads it through the [signed-in browser](signed-in-browser.md), at most once an hour. No X account is needed, and a sign-in to X in that browser isn't used.

X shows visitors only 5 posts, the pinned one and the newest, so posts between two fetches can be missed. Reposts and replies never show.

### Facebook

A Page or a professional profile: `facebook.com/name`. A group, a personal profile or a single post is no source.

Facebook shows a Page's 5 latest posts, so posts between two fetches can be missed. It gives no link to a single post, so a post opens the Page, and images stop loading after a few days.

## Through the signed-in browser

These need the optional [signed-in browser](signed-in-browser.md).

### Reddit

A subreddit or a user's page is read without a Reddit account. Feedora reads it as a page without a feed, so it needs an AI provider too.

The summary of a discussion, a private or over-18 community, and the posts of all the communities you joined (`reddit.com`) need a Reddit sign-in in that browser.

### Other sites

Any page that asks you to sign in, refuses feed readers or loads its articles with JavaScript. Some sites forbid reading them with a program: [check the site's terms](signed-in-browser.md#terms-of-the-sites) first.

## Your mailbox

Newsletters filed in a folder of a mailbox you already have: see [Email newsletters](email-newsletters.md).

## When a site stops working

A site can change its pages at any time. When it does, the source says what failed, and a later Feedora version follows the change.

For X and Facebook, a new version is often not needed. When Feedora can't read their page any more, it downloads one small file, `https://feedora.org/layouts/1.json`, that says where the posts are in the page now, and reads the page again. It asks at most every 6 hours, and only while a source of X or Facebook can't be read. The file holds no code and no address. A change too big for it waits for a new version.

The request tells feedora.org your server's IP address and Feedora's version, and never a source. You can turn this off with **Fix sites automatically** in Settings › Fetching & filters. Nothing is then downloaded, and what was downloaded before isn't used.

A site that can no longer be read, or may no longer be, is turned off in a release: its addresses are refused, and its sources say "Turned off in this version" and keep their articles.

To check at once the sites Feedora reads in their own way, from the host:

```sh
docker exec -it feedora feedora check-sites
```

It prints one line per site, `ok` or what went wrong, and needs network access. X is skipped without the signed-in browser. It leaves out Reddit, which needs the signed-in browser, the sites with known feeds and mail folders.
