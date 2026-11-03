# Changelog

All notable changes to Feedora are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- On first launch Feedora prints a one-time setup code in its log; it is needed to create the account. Passwords need at least 8 characters with a lowercase letter, an uppercase letter and a digit, and must differ from the username.
- Sign in with your username, in any letter case, and password. A session lasts 30 days from its last use. Sign out ends it on this device, Sign out everywhere on every device. After 5 failed sign-ins in a row, each further attempt waits longer, from 1 second up to 5 minutes.
- Feedora refuses requests that would change something unless they come from its own pages at `FEEDORA_PUBLIC_URL`, so other sites can't act on your behalf.
- Feedora keeps a copy of the database in `/data/backups` before it upgrades it, refuses to start if an upgrade fails, and refuses a database made by a newer version.
- A Docker image and a `compose.yaml` that runs it hardened: a non-root user, a read-only root filesystem, no capabilities, and a health check.
- Images published to `ghcr.io/feedoraorg/feedora`: each release for amd64 and arm64 as its version and minor version, `latest` for the newest stable release, and `edge`, amd64 only, for the newest commit that passed the tests.
- Light and dark themes that follow the system setting.
- The bundled Noto Sans font for the scripts of nearly all living languages except Chinese, Japanese and Korean, with no external font service. A page downloads only the scripts it shows.
- The Feedora logo as the browser tab icon and the home-screen icon on iPhone and iPad.
- Feedora can be installed as an app from Chrome, Edge and Android, opening in its own window with the Feedora icon, and the browser's toolbar follows the light or dark theme.
- Feedora refuses to fetch feeds, pages and icons from private, loopback or other local network addresses, including through redirects or DNS answers that change, so feeds on the local network can't be added. Behind an outbound proxy, which resolves names itself, only addresses written in the URL and `localhost` names are refused.
- When Feedora can't be reached, a "Can't reach Feedora, retrying…" banner shows until it answers again, then the open views refresh. After a server update, a "New version available" banner offers to reload; the page never reloads by itself.
- Short notices appear at the bottom, one at a time, for 6 seconds; when they offer Undo, `z` undoes too.
- The server serves the web app itself, compressed and with long-lived caching of its files, and sends a strict Content Security Policy that also forbids embedding Feedora in other sites.
- Sources are fetched every 30 minutes, give or take 10%, with conditional requests so an unchanged feed costs little, and never sooner than the feed's own caching or `Retry-After` headers ask (12 hours at most). A failing source is retried less and less often, down to once every 12 hours, and is never paused; a feed that moved permanently is followed to its new address, and one that answers 410 Gone is marked gone and no longer fetched. Refresh all and Fetch now skip sources fetched in the last 2 minutes. After a restart, overdue sources are fetched over the first 5 minutes.
- Feedora fetches each new article's page and keeps its main text, with its images, tables and links, for reading and search. When the page fails, or gives only a few lines while the feed carries more, the feed's own text is used; a PDF keeps only its title; sources set to "Feed" and Ask HN-style posts use the feed text directly, and articles with no text keep their title.
- A sidebar with a search box, Stream and Starred with their counts, the sources by name with their unread counts and a mark when one is paused, gone or failing for 3 days, and links to Settings and System. From 1200 px wide it sits beside the list and reader, and `b` or the button above the list hides and shows it. On narrower screens it opens as a drawer, with the list and reader side by side from 768 px and one at a time below. The browser tab shows the view and its unread count, such as "(12) Stream · Feedora".
- Filter rules hide new articles, never deleting them: too old when first seen (on by default, 14 days), title keywords or `/regular expressions/`, and blocked domains, which cover their subdomains. Each rule can be limited to source kinds or to chosen sources. Rules apply to articles as they arrive; hidden ones stay out of every list and count.
- The article list of Stream, Starred and each source, newest first, loading 50 more articles as you scroll. Each row shows an unread dot or a dimmed title once read, the source (with "+N sources" when several carry the article), how long ago it arrived, a star when starred, and a "Title only" or "PDF" label. Unread | All above the list is remembered per view on each device; Starred lists every starred article. An empty Unread list says "All caught up", with a button to show all articles. Articles that arrive meanwhile never push the rows: an "N new · Refresh" notice over the list loads them.
