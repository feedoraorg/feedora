---
title: Signed-in browser
weight: 7
---

# Signed-in browser

Some sites refuse feed readers, such as Reddit, or load their posts with JavaScript, such as X. Some also need you to sign in, for example to summarize a Reddit discussion. A second container, a Chromium that Feedora controls, reads them. It is optional: everything else works without it.

## What it needs

- **Disk:** about 1 GB more, for its image.
- **Memory:** about 180 MB at rest, and up to about 1 GB while it reads a page. Plan for 4 GB of RAM in total.

## Add it

Uncomment the `feedora-browser` service and the `browser-data` volume in the repository's `compose.yaml`, or add them to yours:

```yaml
services:
  feedora-browser:
    image: ghcr.io/feedoraorg/feedora-browser:latest
    container_name: feedora-browser
    restart: unless-stopped
    shm_size: 2g   # shared memory for Chromium
    mem_limit: 3g  # maximum memory
    logging:
      driver: local
    volumes:
      - browser-data:/profile

volumes:
  browser-data:
```

Then run `docker compose up -d` again. Nothing else needs to be set: Feedora finds it at `http://feedora-browser:4444` on the Compose network. Neither of its ports is published. To use another address, set [`FEEDORA_BROWSER_URL`](configuration.md).

## Sign in to a site

Open Settings › Account & sign-ins › Signed-in browser and enter the site's address. The site opens in the browser's window, inside Feedora. Sign in as usual, then press **Done**.

| What you read | Sign-in |
|---|---|
| A public subreddit, a Reddit user's page, or an X account | Not needed |
| A private or over-18 subreddit | Needed |
| A Reddit post you save | Only if it is marked over 18 |
| The summary of a Reddit discussion | Needed: signed out, Reddit shows only the first comments |
| The posts of all the subreddits you joined (`reddit.com`) | Needed |

The first time, Reddit can ask you to prove that you are human, even without a sign-in. Open `reddit.com` in the same window, answer, then press **Done**.

Your sign-ins stay in the browser's own volume, `browser-data`. Feedora never sees or stores a password or a cookie. When a site signs you out, its sources say "Signed out: sign in again".

**Reset Feedora** signs the browser out of every site. If the browser isn't running then, delete its volume to remove its sign-ins.

## Add a page

Some pages refuse feed readers, load their articles with JavaScript, or ask you to sign in. For these, use **Analyze with the browser** in Add source. Feedora reads such a source through the browser at most once an hour.

### Terms of the sites

Some sites forbid reading them with a program, even with your own account, and may limit or close the account. Facebook, Instagram and LinkedIn quickly block such browsers.

Check the site's terms before you add a page. You choose what Feedora reads, and you use it at your own risk: the Feedora project is not responsible if a site blocks you or closes your account. The [license](https://github.com/feedoraorg/feedora/blob/main/LICENSE) says the same: Feedora comes without warranty or liability.

## Keep Chromium's sandbox

By default, Chromium runs without its own sandbox, inside the container. To keep the sandbox, save [`chromium.json`](https://github.com/feedoraorg/feedora/blob/main/chromium.json) beside `compose.yaml`, and add this to the service:

```yaml
    security_opt:
      - seccomp=./chromium.json
```
