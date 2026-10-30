# Feedora

A self-hosted, AI-powered news reader for one person.

Feedora collects RSS and Atom feeds, Hacker News and Reddit, keeps the readable text of every article, and uses AI to rank, summarize, discuss and read aloud what it collects, so you stay informed without reading everything. It runs as a single Docker container on your own server, and your data stays there.

> **Status:** early development. There is no release yet and nothing to install.

## What it will do

- **Sources defined by a URL:** paste a feed, a web page (its feed is found automatically), a Reddit listing or a Hacker News page.
- **A full-text archive:** the readable text of every article is kept and searchable.
- **Filters that hide, never delete:** title keywords, blocked domains, age and media-only rules, with a view to restore anything hidden.
- **AI on demand:** summaries and a chat about any article, through any OpenAI-compatible provider, cloud or local, within a monthly budget.
- **Local intelligence:** duplicate stories merged, your own topics, and a personal ranking learned from your 👍 and 👎, all computed on your server.
- **Audio:** listen to an article or its summary, or to an audio digest of the top stories.
- **Fast on phone and desktop:** an installable web app with keyboard shortcuts and light and dark themes.

## Roadmap

| Release | Scope |
|---|---|
| 0.1 | The reader: sources, filters, archive, search, read and unread, star, installable app |
| 0.2 | AI on demand: providers, budget, summaries, chat |
| 0.3 | Local intelligence: duplicates, topics, ranking, semantic search, automatic summaries |
| 0.4 | Audio: Listen and audio digests |
| 1.0 | Public release |

## Development

The backend needs Python 3.13 and [uv](https://docs.astral.sh/uv/). From `backend/`:

```sh
uv sync
uv run feedora dev   # API on 127.0.0.1:8080, auto-reload, data in ./data
uv run pytest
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
