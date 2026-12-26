# Feedora

A personal, self-hosted news reader.

Feedora collects your feeds, sites, newsletters and podcasts, keeps the full text of every article, and uses AI to sort, summarize, translate and read them aloud. It runs as a single Docker container on your own server, and your data stays there.

> **Status:** 0.8, which adds X accounts, Facebook Pages, email newsletters, YouTube transcripts, categories, article translation and the interface in 20 languages, is released. The public 1.0 comes next (see the roadmap below).

## What it does

- **Sources defined by a URL:** paste the address of a feed, a website, or an account or page on a site such as YouTube, X or Hacker News, or import an OPML file. See [all supported sites](docs/supported-sites.md).
- **Sites without a feed:** an AI model reads a page that lists articles once and writes the rules that find them; you review what they find before adding the source, and later fetches make no AI call.
- **Signed-in sites:** with the optional browser container, sign in to sites from Feedora and read pages that need an account or are built in the browser, such as Reddit, with their discussions; Feedora never stores your passwords or cookies.
- **Saved pages:** save any web page as an article, from the app, from Android's share menu or with a bookmarklet.
- **A full-text archive:** the readable text of every article is kept and searchable, and searches can be saved as views.
- **Filters that hide, never delete:** age, title keywords and blocked domains, with a view to restore anything hidden.
- **Fast on phone and desktop:** an installable web app with keyboard shortcuts, light and dark themes, an interface in 20 languages, and categories to group your sources.
- **AI on demand:** summaries, translations and a chat about any article, through any OpenAI-compatible provider, cloud or local. Feedora shows the usage and estimated cost of each month; set a spending limit or prepaid credit at a paid provider, as Feedora does not cap spending.
- **Local intelligence:** duplicate stories merged, your own topics, and a personal ranking learned from your 👍 and 👎, all computed on your server.
- **Topic suggestions:** the AI reads the headlines no topic covers yet and suggests topics for them, which you add, review or dismiss; weekly if you like.
- **Digests and listening:** AI digests of any list's unread articles or of the ones you pick, as text or audio, and Listen, which reads articles, summaries and digests aloud with your device's own voice, for free.
- **Audio:** listen to an article or its summary, or to an audio digest of the top stories.
- **Podcasts and videos:** podcast episodes and audio files play in the player bar, videos in place, and platform players (YouTube, Vimeo, Spotify and more) on request; YouTube videos come with their transcript when YouTube has captions.
- **Feeds of lists:** follow Starred, a topic or a saved search in any feed reader, at a private address.

## Quick start

Feedora runs as one Docker container with Docker Compose, on Docker Engine 20.10.10 or later. Save this as `compose.yaml` (it is also in the repository):

```yaml
services:
  feedora:
    image: ghcr.io/feedoraorg/feedora:latest
    container_name: feedora
    restart: unless-stopped
    ports:
      - "127.0.0.1:8080:8080"  # this machine only; change the first 8080 for another port
    volumes:
      - data:/data

volumes:
  data:
```

Start it with `docker compose up -d`, then open it:

- **On the machine that runs it:** open `http://localhost:8080` in Chrome, Edge or Firefox (Safari needs HTTPS there too).
- **On a server:** put it behind a [reverse proxy](docs/reverse-proxy.md) and open its HTTPS address. Browsers refuse the sign-in cookie over plain HTTP, so `http://your-server:8080` can't sign in. The guide also covers a home network [without a reverse proxy](docs/reverse-proxy.md#without-a-reverse-proxy).

Enter the one-time setup code from `docker logs feedora`. Nothing needs to be set: the time zone comes from your browser when you create the account.

The image runs as a non-root user and holds no setuid or setgid file; Feedora writes only to `/data`. `docker build -t ghcr.io/feedoraorg/feedora:latest .` builds the image from a checkout instead.

## Documentation

The [documentation](docs/README.md) covers the rest of running Feedora: [configuration](docs/configuration.md), the [reverse proxy](docs/reverse-proxy.md), [data and backups](docs/data-and-backups.md), a [forgotten password](docs/forgotten-password.md), the [embedding model](docs/embedding-model.md), the [signed-in browser](docs/signed-in-browser.md), [supported sites and their limits](docs/supported-sites.md), [email newsletters](docs/email-newsletters.md) and [image tags](docs/image-tags.md).

## Roadmap

| Release | Scope |
|---|---|
| 0.1 | The reader: sources, filters, archive, search, read and unread, star, installable app |
| 0.2 | AI on demand: providers, usage, summaries, chat, discussion summaries |
| 0.3 | Local intelligence: duplicates, topics, ranking, semantic search, automatic summaries |
| 0.4 | Digests and listening: text and audio digests, Listen with the device's voice, the player |
| 0.5 | Topic suggestions: topics suggested from uncovered stories, by hand or weekly |
| 0.6 | Sites without a feed: articles found with rules an AI writes once, YouTube, podcasts and videos in the reader |
| 0.7 | Signed-in sites: an optional browser to sign in to sites and read them, Reddit through it |
| 0.8 | X accounts and Facebook Pages read without an account, email newsletters from a mail folder, YouTube transcripts, categories, article translation, the interface in 20 languages |
| 1.0 | Public release |

## Development

The backend needs Python 3.13 and [uv](https://docs.astral.sh/uv/). From `backend/`:

```sh
uv sync
uv run feedora dev   # API on 127.0.0.1:8080, auto-reload, data in ./data
uv run pytest -n 3      # tests on 3 processes; -m timing alone after, as CI does
```

The frontend needs Node 22. From `frontend/`:

```sh
npm ci
npm run dev           # the app on localhost:5173, proxying /api to the backend
npx playwright install chromium   # once, the browser for the end-to-end tests
npx playwright test   # end-to-end tests: builds the app and starts the backend serving it
```

## License

Feedora is free software under the [GNU Affero General Public License v3.0](LICENSE).

Feedora is free, and stays free. If it is useful to you, you can [support its development](https://github.com/sponsors/feedoraorg).
