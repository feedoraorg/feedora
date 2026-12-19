---
title: Data and backups
weight: 4
---

# Data and backups

Everything Feedora keeps is in `/data`, the `data` volume in `compose.yaml` (Docker names it `feedora_data` when the folder is `feedora`): the database `feedora.db`, the secret key `secret.key` unless `FEEDORA_SECRET_KEY` is set, the embedding model in `models/`, and, later, audio. Keep the secret key with the database: without it the AI provider keys in a restored copy can't be read. To back it up, stop the container and copy the volume, or take a snapshot of the filesystem it lives on, then start the container again. To restore, stop the container, put the database back at `/data/feedora.db` and start it. An older copy is upgraded when Feedora starts; a copy made by a newer Feedora is refused.

Before it upgrades an existing database, Feedora copies it to `/data/backups/pre-<version>.db`, named after the schema version it upgrades to, and keeps only that latest copy once the upgrade succeeds. If an upgrade fails, Feedora stops without changing the data that step touched, logs why, and keeps the copy: to go back to the previous Feedora version, stop the container, put the copy at `/data/feedora.db` and start the previous version.

To keep `/data` in a folder of your own instead of a volume, replace `data:/data` with `./data:/data` in `compose.yaml` and give the folder to the user the container runs as: `mkdir data && sudo chown 1000:1000 data`.
