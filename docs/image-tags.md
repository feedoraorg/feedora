---
title: Image tags
weight: 10
---

# Image tags

Images are published to `ghcr.io/feedoraorg/feedora` for amd64 and arm64:

| Tag | Points to |
|---|---|
| `0.1.2` | That exact release |
| `0.1` | The newest release of 0.1 |
| `latest` | The newest stable release |
| `edge` | The newest commit on `main` that passed CI, amd64 only. For testing, never for normal use |
| `0.2.0-edge.345` | One `edge` build: the minor after the newest release, then the number of commits on `main`, so a later build has a higher number. Feedora reports it as its version |

`compose.yaml` follows `latest`. To get fixes without unplanned upgrades, use a minor version such as `0.3` instead. Pre-releases such as `0.3.0-rc.1` get only their own tag.

## The signed-in browser's image

`ghcr.io/feedoraorg/feedora-browser` has the same release tags (`0.1.2`, `0.1`, `latest`). Always use the same tag as Feedora's, `edge` with `edge`, and update both together.

Its stable tags are also rebuilt whenever Debian ships a newer Chromium, with a fixed tag for each rebuild, such as `0.1.2-20261204`. Its `edge` follows `main`, with a numbered tag only for the builds where its own files or Chromium changed.
