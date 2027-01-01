<p align="center">
  <img src=".github/images/logo.svg" width="128" height="128" alt="">
</p>

<h1 align="center">Feedora</h1>

<p align="center">A personal, self-hosted news reader.</p>

<p align="center">
  <a href="https://feedora.org">Website</a> ·
  <a href="https://demo.feedora.org">Demo</a> ·
  <a href="https://feedora.org/docs/">Documentation</a> ·
  <a href="https://github.com/feedoraorg/feedora/releases">Releases</a>
</p>

Feedora collects your RSS feeds, sites, newsletters and podcasts, keeps the full text of your articles, and uses AI to sort, summarize, translate and read them aloud. It is a web app for your computer and your phone, with one account, and runs as a single Docker container on your own server.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/images/reader-dark.webp">
  <img src=".github/images/reader-light.webp" alt="Feedora with its sidebar, a list of articles, and an open article with its summary.">
</picture>

## Features

### Follow

- **Feeds and podcasts:** paste the address of a site and Feedora finds its feed, or import an OPML file.
- **Pages without a feed:** an AI model writes the reading rules once and you check them. Later visits use no AI.
- **Videos and communities:** YouTube channels with their transcripts, Hacker News, Lemmy, Discourse and [more](docs/supported-sites.md).
- **Newsletters:** read from a [folder of your own mailbox](docs/email-newsletters.md).
- **Pages that need a full browser or a sign-in:** read through an [optional second container](docs/signed-in-browser.md), where the site's terms allow it.

### Read

- **Full text:** the readable text of each article is kept and searchable. You can also save any web page.
- **Highlights and notes:** mark a passage, add a note, and find it again later.
- **Listen:** your device's own voice reads articles, summaries and digests aloud.
- **On every screen:** an installable app with keyboard shortcuts, light and dark themes, and an interface in 20 languages.

### Sort, on your server

A [small AI model](docs/embedding-model.md) runs on your server's processor, without a graphics card or a subscription.

- **Merged stories:** articles about the same story become one, with its other sources listed.
- **Topics:** describe a subject once, and new articles are sorted into it.
- **Most relevant:** a ranking that learns from your 👍 and 👎 and your reading.
- **Search:** by words and by meaning, with searches you can keep as views.
- **Trending:** the subjects that several of your sources suddenly cover.

You can also hide articles with filters, by age, title words or domain, and restore what they hid for 30 days.

### Write, with the AI provider you choose

Any OpenAI-compatible service works, in the cloud or on your own machine. It is optional, and Feedora shows the estimated cost.

- **Summaries and translations** of any article.
- **Chat** about an article and the other coverage of its story.
- **Digests** of up to 100 articles, grouped by theme, to read or to listen to like a podcast.

## Your data

Your articles, settings and history are in one folder on your server. Feedora has no telemetry, analytics or update checks. It connects only to your sources and the pages they link to, to the AI provider you choose, and to Hugging Face, once, to download its local model. A cloud provider receives the text it works on. When you open an article, your browser loads its pictures from their own sites.

You can download the database, export your sources as OPML, or follow your lists in another reader through private feeds.

## Quick start

You need a 64-bit server (amd64 or arm64) with 2 cores, 2 GB of RAM and 2 GB of free disk space, and Docker Engine 20.10.10 or later with Docker Compose.

1. Save this as `compose.yaml`:

   ```yaml
   services:
     feedora:
       image: ghcr.io/feedoraorg/feedora:latest
       container_name: feedora
       restart: unless-stopped
       ports:
         - "7755:7755"
       volumes:
         - data:/data

     # The signed-in browser (optional). Remove the # to add it.
     # feedora-browser:
     #   image: ghcr.io/feedoraorg/feedora-browser:latest
     #   container_name: feedora-browser
     #   restart: unless-stopped
     #   shm_size: 2g
     #   volumes:
     #     - browser_data:/profile

   volumes:
     data:
     # browser_data:
   ```

   On a server reachable from the internet, such as a VPS, [close the port](docs/reverse-proxy.md#close-the-port-on-a-public-server) before you start it.

2. Start it:

   ```sh
   docker compose up -d
   ```

3. On the same machine, open `http://localhost:7755` in Chrome, Edge or Firefox. From your phone or another computer, or with Safari, browsers need HTTPS to sign in: [choose the way that fits you](docs/install.md#start-feedora).

4. Create your account with the one-time setup code from the logs:

   ```sh
   docker logs feedora
   ```

The signed-in browser is a second container that reads pages which load with JavaScript or need a sign-in. To add it, now or later, remove the `#` from its lines, `browser_data:` at the end included, then run `docker compose up -d`: Feedora finds it by itself. Plan for 4 GB of RAM in total and 1 GB more disk space, and [check the site's terms](docs/signed-in-browser.md#terms-of-the-sites) first.

Everything else is a setting in the app. For summaries, translations, chat and digests, add an AI provider in Settings › AI.

To update, run `docker compose pull`, then `docker compose up -d`. Before a new major or minor version, read its [release notes](https://github.com/feedoraorg/feedora/releases) and [back up your data](docs/data-and-backups.md#back-up).

The [documentation](docs/README.md) covers the rest, such as the [reverse proxy](docs/reverse-proxy.md), [configuration](docs/configuration.md) and [image tags](docs/image-tags.md).

## Development

The backend needs Python 3.13 and [uv](https://docs.astral.sh/uv/). From `backend/`:

```sh
uv sync
uv run feedora dev                      # the API on 127.0.0.1:7755, with its data in ./data
uv run pytest -n auto -m "not timing"   # the tests, on every core
uv run pytest -m timing                 # the tests that time the app, on their own
```

The frontend needs Node.js 22. From `frontend/`:

```sh
npm ci
npm run dev                       # the app on localhost:5173, with the backend running
npx vitest run                    # the unit tests
npx playwright install chromium   # once, for the end-to-end tests
npx playwright test               # the end-to-end tests, which start their own backend
```

## Contributing

Bug reports and ideas are welcome as [issues](https://github.com/feedoraorg/feedora/issues/new/choose). Pull requests aren't taken: [CONTRIBUTING.md](CONTRIBUTING.md) says why. Report a vulnerability in private, as [SECURITY.md](SECURITY.md) explains.

## License

Feedora is free software under the [GNU Affero General Public License v3.0](LICENSE). The libraries, fonts and icons in its interface keep their own licenses, listed at `/licenses.txt` of every installation. If it is useful to you, you can [support its development](https://github.com/sponsors/feedoraorg).
