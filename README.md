# Feedora

A personal, self-hosted news reader.

Feedora collects your feeds, sites, newsletters and podcasts, keeps the full text of every article, and uses AI to sort, summarize, translate and read them aloud. It runs as a single Docker container on your own server, and your data stays there.

## What it does

- **Sources defined by a URL:** paste the address of a feed, a website, or an account or page on a site such as YouTube or Hacker News, or import an OPML file. See [all supported sites](docs/supported-sites.md).
- **Sites without a feed:** an AI model reads a page that lists articles once and writes the rules that find them; you review what they find before adding the source, and later fetches make no AI call.
- **Signed-in sites:** with the optional browser container, sign in to sites from Feedora and read pages that need an account or load with JavaScript, where the site's terms allow it; Feedora never stores your passwords or cookies.
- **Saved pages:** save any web page as an article, from the app, from Android's share menu or with a bookmarklet.
- **A full-text archive:** the readable text of every article is kept and searchable, and searches can be saved as views.
- **Filters that hide what you don't want:** by age, title keywords and blocked domains, with a view to restore anything they hid in the last 30 days.
- **Fast on phone and desktop:** an installable web app with keyboard shortcuts, light and dark themes, an interface in 20 languages, and categories to group your sources.
- **AI on demand:** summaries, translations and a chat about any article, through any OpenAI-compatible provider, cloud or local. Feedora shows the usage and estimated cost of each month; set a spending limit or prepaid credit at a paid provider, as Feedora does not cap spending.
- **Local intelligence:** duplicate stories merged, your own topics, and a personal ranking learned from your 👍 and 👎, all computed on your server.
- **Topic suggestions:** the AI reads the headlines no topic covers yet and suggests topics for them, which you add, review or dismiss; weekly if you like.
- **Digests and listening:** AI digests of any list's unread articles or of the ones you pick, as text or audio, and Listen, which reads articles, summaries and digests aloud with your device's own voice, for free.
- **Podcasts and videos:** podcast episodes and audio files play in the player bar, videos in place, and platform players (YouTube, Vimeo, Spotify and more) on request; YouTube videos come with their transcript when YouTube has captions.
- **Feeds of lists:** follow Starred, a category, a topic or a saved search in any feed reader, at a private address.

## Quick start

Feedora runs as one Docker container. You need a 64-bit server (amd64 or arm64) with 2 cores, 2 GB of RAM and 2 GB of free disk space, and Docker Engine 20.10.10 or later with Docker Compose. Save this as `compose.yaml` (it is also in the repository):

```yaml
services:
  feedora:
    image: ghcr.io/feedoraorg/feedora:latest
    container_name: feedora
    restart: unless-stopped
    ports:
      - "127.0.0.1:7755:7755"
    logging:
      driver: local  # keeps at most 100 MB of logs
    volumes:
      - data:/data

volumes:
  data:
```

Start it with `docker compose up -d`, then open it:

- **On the machine that runs it:** open `http://localhost:7755` in Chrome, Edge or Firefox (Safari needs HTTPS there too).
- **From your phone or another computer:** browsers need HTTPS to sign in. The [install guide](docs/install.md#start-feedora) helps you choose how: Tailscale, a reverse proxy, or plain HTTP on a home network you trust.

Enter the one-time setup code from `docker logs feedora`. Nothing else needs to be set: the time zone comes from your browser when you create the account. Summaries, translations, chat and digests need an AI provider, which you add in Settings › AI.

The image runs as a non-root user and holds no setuid or setgid file; Feedora writes only to `/data`. `docker build -t ghcr.io/feedoraorg/feedora:latest .` builds the image from a checkout instead.

## Documentation

The [documentation](docs/README.md) covers the rest of running Feedora: [configuration](docs/configuration.md), the [reverse proxy](docs/reverse-proxy.md), [data and backups](docs/data-and-backups.md), a [forgotten password](docs/forgotten-password.md), the [embedding model](docs/embedding-model.md), the [signed-in browser](docs/signed-in-browser.md), [supported sites and their limits](docs/supported-sites.md), [email newsletters](docs/email-newsletters.md) and [image tags](docs/image-tags.md).

## Development

The backend needs Python 3.13 and [uv](https://docs.astral.sh/uv/). From `backend/`:

```sh
uv sync
uv run feedora dev   # API on 127.0.0.1:7755, auto-reload, data in ./data
uv run pytest -n auto   # tests on every core; -m timing alone after, as CI does
```

The frontend needs Node 22. From `frontend/`:

```sh
npm ci
npm run dev           # the app on localhost:5173, proxying /api to the backend
npx playwright install chromium   # once, the browser for the end-to-end tests
npx playwright test   # end-to-end tests: builds the app and starts the backend serving it
```

## Contributing

Bug reports and ideas are welcome as [issues](https://github.com/feedoraorg/feedora/issues/new/choose); pull requests aren't taken. See [CONTRIBUTING.md](CONTRIBUTING.md), and [SECURITY.md](SECURITY.md) to report a vulnerability in private.

## License

Feedora is free software under the [GNU Affero General Public License v3.0](LICENSE).

Feedora is free, and stays free. If it is useful to you, you can [support its development](https://github.com/sponsors/feedoraorg).
