# Feedora

A self-hosted, AI-powered news reader for one person.

Feedora collects RSS and Atom feeds and Hacker News, keeps the readable text of every article, and uses AI to rank, summarize, discuss and read aloud what it collects, so you stay informed without reading everything. It runs as a single Docker container on your own server, and your data stays there.

> **Status:** 0.8, which adds X accounts, Facebook Pages, email newsletters, YouTube transcripts, categories, article translation and the interface in 20 languages, is released. The public 1.0 comes next (see the roadmap below).

## What it does

- **Sources defined by a URL:** paste a feed, a web page (its feed is found automatically), a YouTube channel or playlist, an X account, a Facebook Page, a Google News page, a Hacker News page or a folder of your mailbox for email newsletters, or import an OPML file.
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

Feedora runs as one Docker container with Docker Compose, on Docker Engine 25 or later. Save this as `compose.yaml` (it is also in the repository):

```yaml
services:
  feedora:
    image: ghcr.io/feedoraorg/feedora:latest
    container_name: feedora
    restart: unless-stopped
    ports:
      - "8080:8080"
    volumes:
      - data:/data

volumes:
  data:
```

Then start it with `docker compose up -d`, and open the setup page with the one-time code from `docker logs feedora`. Nothing needs to be set: the time zone comes from your browser when you create the account.

Feedora listens on port 8080. The image runs as a non-root user and holds no setuid or setgid file; Feedora writes only to `/data`. `docker build -t ghcr.io/feedoraorg/feedora:latest .` builds the image from a checkout instead.

### Configuration

These optional environment variables configure the deployment; add the ones you need under `environment:` in `compose.yaml`. Everything else is a setting in the app.

| Variable | Default | Purpose |
|---|---|---|
| `FEEDORA_PUBLIC_URL` | unset | The URL you open Feedora at, such as `https://feedora.example.com`. Optional: requests that change something must come from Feedora's own pages, which current browsers say on their own. Set it if you use an older browser and your reverse proxy doesn't pass on the `Host` header |
| `FEEDORA_SECRET_KEY` | unset: Feedora generates `/data/secret.key` | Encrypts the AI provider keys stored in the database. If set, at least 32 characters, such as the output of `openssl rand -base64 32` |
| `TZ` | unset: the Time zone setting | The IANA time zone for schedules and dates, such as `Europe/Paris`. Optional: Feedora takes your browser's when you create the account, and Settings > Appearance & language changes it; `TZ` overrides that setting. The signed-in browser runs in the same zone |
| `FEEDORA_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `FEEDORA_FALLBACK_USER_AGENT` | a current Chrome on Windows | The browser User-Agent used for the sites that refuse feed readers; `off` to never use one |
| `FEEDORA_EMBEDDING_MODEL` | unset: the built-in model | A folder holding another embedding model: `model.onnx`, `tokenizer.json` and a `feedora-model.toml` with the keys of the built-in one's |
| `FEEDORA_BROWSER_URL` | `http://browser:4444` | The WebDriver address of the signed-in browser (Signed-in browser, below) |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | unset | An outbound proxy for all of Feedora's requests |

Feedora asks every site as itself, `Feedora/<version>`. Some sites answer 403 to any client that is no browser, feed readers included. When a feed does, Feedora asks it once more with a browser's User-Agent and, if that works, keeps reading that source this way: its feed, and its articles on the same site, never another site. The System page says which sources are read as a browser. `FEEDORA_FALLBACK_USER_AGENT` sets another browser's User-Agent, and `off` makes Feedora ask as itself only; those sites then can't be added.

Without `FEEDORA_SECRET_KEY`, Feedora writes 32 random bytes, in base64, to `/data/secret.key` on its first start, readable only by its user, and reuses them. To keep the secret out of `/data`, copy the file's content into `FEEDORA_SECRET_KEY`; the variable wins over the file. If the secret changes or is lost, the AI provider keys saved with it can no longer be read: Feedora says so on the System page, and each key must be entered again.

### Reverse proxy

Put Feedora behind your reverse proxy, which terminates TLS and forwards to port 8080. Until the 1.0 security review, keep it on a private network, for example behind a VPN. Docker publishes port 8080 on every interface of the host, past its firewall: if the proxy runs on the same host, outside Docker, change the port line to `"127.0.0.1:8080:8080"`.

### Data and backups

Everything Feedora keeps is in `/data`, the `data` volume in `compose.yaml` (Docker names it `feedora_data` when the folder is `feedora`): the database `feedora.db`, the secret key `secret.key` unless `FEEDORA_SECRET_KEY` is set, the embedding model in `models/`, and, later, audio. Keep the secret key with the database: without it the AI provider keys in a restored copy can't be read. To back it up, stop the container and copy the volume, or take a snapshot of the filesystem it lives on, then start the container again. To restore, stop the container, put the database back at `/data/feedora.db` and start it. An older copy is upgraded when Feedora starts; a copy made by a newer Feedora is refused.

Before it upgrades an existing database, Feedora copies it to `/data/backups/pre-<version>.db`, named after the schema version it upgrades to, and keeps only that latest copy once the upgrade succeeds. If an upgrade fails, Feedora stops without changing the data that step touched, logs why, and keeps the copy: to go back to the previous Feedora version, stop the container, put the copy at `/data/feedora.db` and start the previous version.

To keep `/data` in a folder of your own instead of a volume, replace `data:/data` with `./data:/data` in `compose.yaml` and give the folder to the user the container runs as: `mkdir data && sudo chown 1000:1000 data`.

### Forgotten password

Set a new password from the host, while Feedora runs:

```sh
docker exec -it feedora feedora reset-password
```

It shows the username, asks for the new password twice without showing it, and signs out every device. If too many failed sign-ins made Feedora wait, the wait still applies; it lasts at most 5 minutes, and a restart ends it.

### Embedding model

Feedora turns each article into a vector, on your machine, with Granite Embedding 97M Multilingual R2 by IBM (Apache License 2.0). The first time there is an article to embed, it downloads the model's two files (about 120 MB) from Hugging Face into `/data/models/`, from a fixed version, and checks each against its SHA-256. If the download fails, the System page says so and Feedora tries again later, after 1 minute, then twice as long each time, up to 6 hours. Everything else works meanwhile.

If the model changes, through `FEEDORA_EMBEDDING_MODEL` or a Feedora update that pins another version, while vectors of the old one exist, Feedora stops making vectors and says so. Delete the old vectors, then restart Feedora, which embeds every article again, newest first:

```sh
docker exec -it feedora feedora reset-embeddings
```

To check how well the Most relevant order ranks, print, for each of the last 8 weeks, how many of the stories that arrived you read among the top 10% and among all of them, and the ratio of the two (1.5x or more means Most relevant puts what you read first):

```sh
docker exec -it feedora feedora ranking-quality
```

### Signed-in browser

Some sites refuse feed readers or build their pages in the browser (Reddit), and some show their pages only to signed-in readers (X's home page). An optional second container, a Chromium that Feedora drives, reads them. To add it, uncomment the `browser` service and the `browser` volume in the repository's `compose.yaml`, or add them to yours:

```yaml
services:
  browser:
    image: ghcr.io/feedoraorg/feedora-browser:latest
    container_name: feedora-browser
    restart: unless-stopped
    shm_size: 2g
    mem_limit: 2.5g
    volumes:
      - browser:/profile

volumes:
  browser:
```

Then run `docker compose up -d` again. Nothing else needs to be set: Feedora finds it at `http://browser:4444` on the compose network, and neither of its ports is published. `FEEDORA_BROWSER_URL` points Feedora at another address.

Once it answers, Settings > Account & sign-ins > Signed-in browser opens a site in the browser's window, inside Feedora, to sign in there as on any site; press Done when signed in. A sign-in is needed only for what an account alone sees, such as Reddit's or X's home page; a public subreddit or an X account is read without one. Summarizing a Reddit discussion does need a Reddit sign-in there: signed out, Reddit shows only a thread's first comments. Saving a Reddit post's link doesn't, unless the post is marked over 18. The browser keeps the sign-ins in its `browser` volume; Feedora never sees or stores a password or a cookie. Add source then offers **Analyze with the browser** for a page that refuses feed readers, builds its list by script or asks to sign in, and such a source is read through the browser at most once an hour. When a site signs you out, its sources say "Signed out: sign in again".

- **Chromium's sandbox:** the block runs Chromium without its own sandbox, inside the container. To keep the sandbox, uncomment `security_opt` too, and save [`chromium.json`](chromium.json) from this repository beside `compose.yaml`.
- **What it costs:** about 180 MB of memory at rest and up to about 1 GB while it reads a page such as Reddit's, on an Intel N150; about 1 GB of disk for its image. The block caps it at 2.5 GB.
- **Site rules:** a site's terms may forbid reading it with a program, even signed in; that is your choice for your own account. Facebook, Instagram and LinkedIn quickly block such browsers.

### Supported sites and their limits

Most sites are read through their feed. A few are read in their own way, and these depend on the site keeping what Feedora reads:

| Site | How Feedora reads it | Limits |
|---|---|---|
| Hacker News | Algolia's search and items API | The newest 50 stories of a page at each fetch |
| YouTube | The channel's or playlist's feed | The 15 newest videos, with their transcripts when YouTube has captions (best effort: YouTube offers no official way) |
| Google News, GitHub | Their own feeds, found from the page's address | Google News gives headlines, not articles |
| X | The account's public page, signed out; best effort | Its pinned post and newest posts only (5), so posts between two fetches can be missed; no reposts or replies |
| Facebook | The Page Plugin Facebook offers to sites, signed out; best effort | A Page's 5 latest posts, so posts between two fetches can be missed; no link to a single post; images stop loading after a few days; no groups or personal profiles |
| Reddit | The signed-in browser | Summarizing a discussion needs a Reddit sign-in there |
| Email newsletters | A folder of your mailbox, over IMAP with TLS, read only | See below |
| Pages without a feed | Rules an AI model writes once | They stop finding articles when the page's layout changes; Feedora then says so |

A site can change what it serves at any time. When it does, the source says what failed, and a later Feedora version follows the change. A site that can no longer be read, or may no longer be, is turned off in a release: its addresses are refused, and its sources say "Turned off in this version" and keep their articles. To check these sites at once (Reddit, which needs the signed-in browser, and pages without a feed aside), from the host:

```sh
docker exec -it feedora feedora check-sites
```

It prints one line per site, `ok` or what went wrong, and needs network access.

### Email newsletters

Subscribe to newsletters with a mailbox you already have, have your mail provider file them in a folder (a filter or rule there), and add that folder as a source:

```
imaps://you%40example.com:app-password@imap.example.com/Newsletters
```

- Use an **app password**, which your provider lets you create and revoke on its own (Gmail, iCloud, Fastmail, Yahoo and most others offer one), rather than your account's password. Encode `@` in the user name as `%40`, and any `/`, `:` or `%` in the password the same way. With no folder, the inbox is read.
- Feedora only reads: it never marks, moves or deletes mail, and never sends any. The address's password is hidden everywhere Feedora shows it.
- The first fetch takes the folder's 20 newest emails, later fetches the new ones (50 at a time). Each email is an article with its own text, so it has no Open original or Share; its tracking pixels are removed, but its other pictures load from the sender's servers when you read it. An email over 5 MB is skipped.
- Providers that only allow their own sign-in screen (OAuth), such as Outlook.com, can't be read, nor can a mail server on your local network. OPML export leaves mail folders out.

### Image tags

Images are published to `ghcr.io/feedoraorg/feedora` for amd64 and arm64:

| Tag | Points to |
|---|---|
| `0.1.2` | That exact release |
| `0.1` | The newest release of 0.1 |
| `latest` | The newest stable release |
| `edge` | The newest commit on `main` that passed CI, amd64 only. For testing, never for normal use |
| `0.2.0-edge.345` | One `edge` build: the minor after the newest release, then the number of commits on `main`, so a later build has a higher number. Feedora reports it as its version |

`compose.yaml` follows `latest`. To get fixes without unplanned upgrades, pin a minor version such as `0.3` instead. Pre-releases such as `0.3.0-rc.1` get only their own tag.

The signed-in browser's image, `ghcr.io/feedoraorg/feedora-browser`, has the same release tags (`0.1.2`, `0.1`, `latest`): run the browser with the same tag as Feedora, and `edge` with `edge`. Its stable tags are also rebuilt whenever Debian ships a newer Chromium, with a fixed tag for each rebuild, such as `0.1.2-20261204`. Its `edge` follows `main`, with a numbered tag only for the builds where its own files or Chromium changed.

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
