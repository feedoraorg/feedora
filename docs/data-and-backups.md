---
title: Data and backups
weight: 4
---

# Data and backups

Everything Feedora keeps is in `/data`, the `data` volume of `compose.yaml`.

| In `/data` | What it is |
|---|---|
| `feedora.db` | Your articles, settings and history |
| `secret.key` | The key to your saved passwords: AI providers and mail folders. Not there if you set `FEEDORA_SECRET_KEY` |
| `models/` | The [embedding model](embedding-model.md). Feedora downloads it again if needed |
| `audio/` | The audio of your digests |
| `backups/` | The copy made before an upgrade, and what a restore replaced |

## Back up

Run these commands in the folder of `compose.yaml`, on Linux, macOS or WSL. They work with a volume and with a [folder](#use-a-folder-instead-of-a-volume).

- **The database only:** download it in Settings › Data. The file is compressed (`.gz`). It has no secret key and no audio.
- **Everything:** stop Feedora, copy `/data` without the model, then start it again:

  ```sh
  docker compose stop feedora
  docker compose run --rm -T feedora tar -cz -C /data --exclude=./models . > feedora-data.tar.gz
  docker compose up -d
  ```

Keep your copies private, and one of them on another machine. Keep your `compose.yaml` too, with `FEEDORA_SECRET_KEY` if you set it: without the secret key, you have to enter your AI provider keys and mail folder passwords again.

The sign-ins of the [signed-in browser](signed-in-browser.md) are in its own volume. They aren't in these copies: sign in again on a new server.

## Restore the database

`feedora restore` takes a downloaded copy, compressed or not. It checks the copy first: if the file is damaged or isn't Feedora's, nothing changes.

1. Stop Feedora:

   ```sh
   docker compose stop feedora
   ```

2. Restore your copy, named `feedora.db.gz` here:

   ```sh
   docker compose run --rm -T feedora feedora restore - < feedora.db.gz
   ```

3. Start Feedora:

   ```sh
   docker compose up -d
   ```

What the copy replaces is kept in `/data/backups/before-restore-…`: the database and the audio of your digests. The command prints the folder's name, and how to go back to it. Once all is well, delete the folder, which takes as much space as your database:

```sh
docker compose exec feedora sh -c 'rm -r /data/backups/before-restore-*'
```

An old copy also brings back its password, signed-in devices and feed addresses. Afterwards, sign out your other devices. If you changed your password or a feed address since the copy, change it again.

## Restore everything

On a new server, or with a new volume, put back `compose.yaml` and your copy, then:

```sh
docker compose run --rm -T feedora tar -xz -C /data < feedora-data.tar.gz
docker compose up -d
```

Do this only when `/data` is empty. If Feedora already started there, restore the database only.

## If an upgrade fails

Before an upgrade changes the database, Feedora saves a copy in `/data/backups/`. It keeps only the latest one. A failed upgrade stops Feedora, and the log says why: `docker logs feedora`. If the copy itself failed, nothing changed: just do step 3.

To go back to the previous version:

1. Stop Feedora, then find the copy's name:

   ```sh
   docker compose stop feedora
   docker compose run --rm feedora ls -l /data/backups
   ```

2. Restore it. What you did since the upgrade is not in it:

   ```sh
   docker compose run --rm feedora feedora restore /data/backups/pre-0001.db
   ```

3. In `compose.yaml`, set the [previous version](image-tags.md) as the image's tag. Do the same for `feedora-browser` if you use it. Then start Feedora:

   ```sh
   docker compose up -d
   ```

## Use a folder instead of a volume

In `compose.yaml`, replace `data:/data` with `./data:/data`. Then create the folder:

```sh
mkdir data && sudo chown 1000:1000 data
```

## Move from another reader

Export an OPML file from your reader, then choose **Import OPML** in Settings › Fetching & filters.

- Each feed keeps its name. Its folder becomes its category: the innermost one, or the first when the feed is in several.
- Feedora asks each feed once before it adds it. The summary lists those it couldn't add. You can import the same file again later: the feeds already there are skipped.
- A file holds 500 feeds at most. Split a larger one into several OPML files.
- An OPML file lists feeds and nothing else. Stars, read articles and filters stay in your reader, and a feed paused there is active here.

Keep your old reader until the articles have arrived and you have checked what couldn't be added.

## Move to another app

- **Your sources:** export an OPML file in Settings › Fetching & filters. It leaves out mail folders, pages without a feed and Saved pages. Some sources, such as those of Hacker News, are in it as page addresses, which most readers can't follow. The file holds any password or token your addresses contain.
- **Your lists:** in the ⋯ menu of Starred, a category, a topic or a saved search, choose **Feed address…**. Another reader can follow it while Feedora runs. It holds the list's 50 newest articles, so it can't move all your stars. Anyone with that address can read the list.
- **Your stars, highlights, notes and saved pages:** no other reader imports them. Download the database in Settings › Data and keep the file. Once unpacked, it is a standard SQLite database, which many free tools open.
