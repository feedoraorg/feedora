---
title: Signed-in browser
weight: 7
---

# Signed-in browser

Some pages load their articles with JavaScript, and some show them only once you sign in. A second container, a Chromium that Feedora controls, reads them. It is optional: everything else works without it.

## Terms of the sites

Many sites, large social networks and forums above all, forbid reading them with a program without their permission, even with your own account, and may block your address, or limit or close the account. Feedora has no such permission from any site: read a site's terms before you add it.

You choose what Feedora reads, and you use it at your own risk: the Feedora project is not responsible if a site blocks you or closes your account. The [license](https://github.com/feedoraorg/feedora/blob/main/LICENSE) says the same: Feedora comes without warranty or liability. Feedora is not affiliated with any site named in this documentation.

## What it needs

- **Disk:** about 1 GB more, for its image.
- **Memory:** about 180 MB at rest, and up to about 1 GB while it reads a page. Plan for 4 GB of RAM in total.

## Add it

Uncomment the `feedora-browser` service and the `browser_data` volume in the repository's `compose.yaml`, or add them to yours:

```yaml
services:
  feedora-browser:
    image: ghcr.io/feedoraorg/feedora-browser:latest
    container_name: feedora-browser
    restart: unless-stopped
    shm_size: 2g
    volumes:
      - browser_data:/profile

volumes:
  browser_data:
```

Then run `docker compose up -d` again. Nothing else needs to be set: Feedora finds it at `http://feedora-browser:4444` on the Compose network. Neither of its ports is published. To use another address, set [`FEEDORA_BROWSER_URL`](configuration.md).

## Sign in to a site

Open Settings › Account & sign-ins › Signed-in browser and enter the site's address. The site opens in the browser's window, inside Feedora. Sign in as usual, then press **Done**.

Sign in only for what an account alone can see: a public page needs no sign-in. Once you are signed in to a site, Feedora usually reads its pages with that account, public ones included.

A site can ask you to prove that you are human. Open it in the same window, answer, then press **Done**.

Your sign-ins stay in the browser's own volume, `browser_data`. What you type in its window passes through Feedora to the browser, and Feedora never stores it. It never reads or stores a cookie. When a site signs you out, its sources say "Signed out: sign in again".

**Reset Feedora** signs the browser out of every site. A site can keep a sign-in outside its cookies. To be sure that nothing is left, or if the browser isn't running then, delete its volume.

## Add a page

Some pages refuse feed readers, load their articles with JavaScript, or ask you to sign in. For these, use **Analyze with the browser** in Add source. Feedora reads such a source through the browser at most once an hour.

## Keep Chromium's sandbox

By default, Chromium runs without its own sandbox, inside the container. To keep the sandbox, save [`chromium.json`](https://github.com/feedoraorg/feedora/blob/main/chromium.json) beside `compose.yaml`, and add this to the service. If it has a `security_opt` list already, add the second line to that list:

```yaml
    security_opt:
      - seccomp=./chromium.json
```
