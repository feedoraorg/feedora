---
title: Data and backups
weight: 4
---

# Data and backups

Everything Feedora keeps is in one folder, `/data`. It is the `data` volume in `compose.yaml`, which Docker names `feedora_data` when the folder of your file is `feedora`.

| In `/data` | What it is |
|---|---|
| `feedora.db` | The database: articles, settings and history |
| `secret.key` | The key that encrypts your AI provider keys and mail folder passwords, unless you set `FEEDORA_SECRET_KEY` |
| `models/` | The [embedding model](embedding-model.md), downloaded again if it is missing |
| `audio/` | The audio files of your digests |
| `backups/` | The copy made before an upgrade |

New files there can be read only by the user the container runs as. Files made by Feedora 0.8 or earlier keep the permissions they had.

## Back up

Stop the container, copy the volume or take a snapshot of its filesystem, then start the container again. Keep the secret key with the database: without it, the AI provider keys and mail folder passwords in the copy can't be read.

You can also download the database at any time, in Settings › Data. It is a compressed copy (`.gz`), without the secret key and the audio files. It contains everything else, so keep it private.

## Restore

Stop the container, put the database back at `/data/feedora.db`, and start the container. Decompress a downloaded copy first, with `gunzip`. Feedora upgrades an older copy when it starts. The copy brings back its account, signed-in devices and feed addresses, so sign out other devices and change the feed addresses you had replaced since. It refuses a copy made by a newer version.

## Upgrades

Before it upgrades the database, Feedora copies it to `/data/backups/pre-<version>.db`, named after the schema version it upgrades to. It keeps only the latest copy.

Version 0.8 stored the passwords of mail folders unencrypted. A copy it made holds them readable, and so does the one made by the upgrade from it. To make them useless, revoke the app password at your mail provider and give the folder a new one, in the source's Edit URL.

If an upgrade fails, Feedora stops, logs why, and leaves the data of the failed step unchanged. To go back to the previous version, stop the container, put the copy at `/data/feedora.db`, and start the previous version.

## Use a folder instead of a volume

Replace `data:/data` with `./data:/data` in `compose.yaml`, and give the folder to the user the container runs as:

```sh
mkdir data && sudo chown 1000:1000 data
```

## Take your data elsewhere

- **Your sources:** export them as an OPML file, in Settings › Fetching & filters. Pages read with rules are not in the file, since no other reader could read them, and neither are mail folders.
- **Your lists:** follow Starred, a category, a topic or a saved search in another feed reader. Choose **Feed address…** in the list's ⋯ menu. Anyone with that address can read the list.
