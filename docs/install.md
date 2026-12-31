---
title: Install
weight: 1
---

# Install

Feedora runs as one Docker container.

## What you need

- **A server:** a small VPS or home server is enough, with 2 cores, 2 GB of RAM and 2 GB of free disk space. The optional [signed-in browser](signed-in-browser.md) needs more.
- **A 64-bit system:** amd64 or arm64.
- **Docker:** Docker Engine 20.10.10 or later, with Docker Compose.
- **A browser:** Chrome or Edge 129, Firefox 133, Safari 18.4, or later.

## Start Feedora

1. Save this as `compose.yaml` (it is also in the repository):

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

   volumes:
     data:
   ```

   Other machines can reach port 7755, so a reverse proxy can run anywhere on your network. On a server reachable from the internet, such as a VPS, [close the port](reverse-proxy.md#close-the-port-on-a-public-server) first.

2. Start it:

   ```sh
   docker compose up -d
   ```

   If you added the recommended settings of the home page and a container doesn't start, with `operation not permitted`, Docker was probably installed as a snap on Ubuntu. Remove `security_opt` and its `no-new-privileges` line from each service, or install Docker from [its own packages](https://docs.docker.com/engine/install/ubuntu/). Then start again.

3. Open Feedora.

   **On the machine that runs it**, open `http://localhost:7755` in Chrome, Edge or Firefox. With Safari, follow the table below instead.

   **From your phone or another computer**, browsers need HTTPS to sign in. Choose what fits you, and follow its steps:

   | Your case | What to use |
   |---|---|
   | You want the easiest way, only for your own devices | [Tailscale](reverse-proxy.md#tailscale-private-without-a-domain) |
   | You already have a reverse proxy | [Your reverse proxy](reverse-proxy.md) |
   | You have a domain, but no reverse proxy | [Caddy](reverse-proxy.md#caddy-with-your-own-domain) |
   | You stay on a home network you trust | [Plain HTTP](reverse-proxy.md#without-https-on-your-home-network), with one setting |

4. Enter the one-time setup code from the logs:

   ```sh
   docker logs feedora
   ```

   Each start makes a new code until the account exists: use the last one.

Nothing else needs to be set. The time zone comes from your browser when you create the account, and everything else is a setting in the app.

Summaries, translations, chat and digests need an AI provider, in the cloud or on your own machine. Add one in Settings › AI. Without it, topics, ranking, duplicates and search still work.

Keep `compose.yaml` in the same folder: Docker names the volume after it. If Feedora asks for a setup code when you already have an account, it is on another volume. Don't create an account: go back to the first folder, or look for the volume with `docker volume ls`.

## Update

Before a new major or minor version, such as 1.1 after 1.0, read its [release notes](https://github.com/feedoraorg/feedora/releases) and [make a copy of your data](data-and-backups.md#back-up). Then:

```sh
docker compose pull
docker compose up -d
```

The first command downloads the new image of every service in your `compose.yaml`, and the second restarts the ones that changed. If you added the [signed-in browser](signed-in-browser.md) to this file, it is updated too.

Feedora copies its database before an upgrade that changes it. If the new version doesn't start, see [If an upgrade fails](data-and-backups.md#if-an-upgrade-fails). To choose which versions you get, see [Image tags](image-tags.md).

## Remove Feedora

This removes the containers and keeps your data. `docker compose up -d` brings Feedora back:

```sh
docker compose down
```

This also deletes your data for good, with every volume named in `compose.yaml`: Feedora's, the signed-in browser's, and Caddy's if you added it:

```sh
docker compose down --volumes
```

If you use a [folder instead of a volume](data-and-backups.md#use-a-folder-instead-of-a-volume), delete it yourself. Your backups stay where you put them.

To start over without removing anything, use Settings › Data › Reset Feedora.

## About the image

The image runs as a non-root user and holds no setuid or setgid file. Feedora writes only to `/data`. To build the image yourself, run `docker build -t ghcr.io/feedoraorg/feedora:latest .` in a checkout of the repository.
