---
title: Signed-in browser
weight: 7
---

# Signed-in browser

Some sites refuse feed readers or build their pages in the browser (Reddit), and some show their pages only to signed-in readers (X's home page). An optional second container, a Chromium that Feedora drives, reads them. To add it, uncomment the `feedora-browser` service and the `browser-data` volume in the repository's `compose.yaml`, or add them to yours:

```yaml
services:
  feedora-browser:
    image: ghcr.io/feedoraorg/feedora-browser:latest
    container_name: feedora-browser
    restart: unless-stopped
    shm_size: 2g   # shared memory for Chromium
    mem_limit: 3g  # maximum memory
    volumes:
      - browser-data:/profile

volumes:
  browser-data:
```

Then run `docker compose up -d` again. Nothing else needs to be set: Feedora finds it at `http://feedora-browser:4444` on the compose network, and neither of its ports is published. `FEEDORA_BROWSER_URL` points Feedora at another address.

Once it answers, Settings > Account & sign-ins > Signed-in browser opens a site in the browser's window, inside Feedora, to sign in there as on any site; press Done when signed in. A sign-in is needed only for what an account alone sees, such as Reddit's or X's home page; a public subreddit or an X account is read without one. Summarizing a Reddit discussion does need a Reddit sign-in there: signed out, Reddit shows only a thread's first comments. Saving a Reddit post's link doesn't, unless the post is marked over 18. The browser keeps the sign-ins in its `browser-data` volume; Feedora never sees or stores a password or a cookie. Add source then offers **Analyze with the browser** for a page that refuses feed readers, builds its list by script or asks to sign in, and such a source is read through the browser at most once an hour. When a site signs you out, its sources say "Signed out: sign in again".

- **Chromium's sandbox:** the block runs Chromium without its own sandbox, inside the container. To keep the sandbox, uncomment `security_opt` too, and save [`chromium.json`](https://github.com/feedoraorg/feedora/blob/main/chromium.json) from this repository beside `compose.yaml`.
- **What it costs:** about 180 MB of memory at rest and up to about 1 GB while it reads a page such as Reddit's, on an Intel N150; about 1 GB of disk for its image. The block caps it at 3 GB.
- **Site rules:** a site's terms may forbid reading it with a program, even signed in; that is your choice for your own account. Facebook, Instagram and LinkedIn quickly block such browsers.
