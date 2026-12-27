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
| `backups/` | The copy made before an upgrade |

## Back up

- **The database only:** download it in Settings › Data. The file is compressed (`.gz`). It has no secret key and no audio.
- **Everything:** stop Feedora, copy the volume, then start it again. If you set `FEEDORA_SECRET_KEY`, keep it with your copy.

Keep your copies private. Without the secret key, you have to enter your AI provider keys and mail folder passwords again.

## Restore

Run these in the folder of `compose.yaml`. Your copy is named `feedora.db` here: decompress a downloaded one with `gunzip`, then rename it.

1. Stop Feedora:

   ```sh
   docker compose stop feedora
   ```

2. Put your copy in place:

   ```sh
   docker compose run --rm -v ./feedora.db:/tmp/restore.db:ro feedora sh -c 'cp /tmp/restore.db /data/restore.db && rm -f /data/feedora.db-wal /data/feedora.db-shm && mv /data/restore.db /data/feedora.db'
   ```

3. Start Feedora:

   ```sh
   docker compose up -d
   ```

If step 2 says "Permission denied", run `chmod 644 feedora.db` and try again. Don't use `docker cp`: Feedora couldn't write to the file.

An old copy also brings back its password, signed-in devices and feed addresses. Afterwards, sign out your other devices. If you changed your password or a feed address since the copy, change it again.

## If an upgrade fails

Before an upgrade changes the database, Feedora saves a copy in `/data/backups/`. It keeps only the latest one. A failed upgrade stops Feedora, and the log says why. If the copy itself failed, nothing changed: just do step 1.

To go back to the previous version:

1. In `compose.yaml`, set the [previous version](image-tags.md) as the image's tag. Do the same for `feedora-browser` if you use it.
2. Restore as above, with this command as step 2. Use the name of your copy, shown in the log.

   ```sh
   docker compose run --rm feedora sh -c 'cp /data/backups/pre-0001.db /data/restore.db && rm -f /data/feedora.db-wal /data/feedora.db-shm && mv /data/restore.db /data/feedora.db'
   ```

## Use a folder instead of a volume

In `compose.yaml`, replace `data:/data` with `./data:/data`. Then create the folder:

```sh
mkdir data && sudo chown 1000:1000 data
```

## Move to another app

- **Your sources:** export an OPML file in Settings › Fetching & filters. It leaves out mail folders and pages without a feed.
- **Your lists:** in the ⋯ menu of Starred, a category, a topic or a saved search, choose **Feed address…**. Another reader can follow it. Anyone with that address can read the list.
