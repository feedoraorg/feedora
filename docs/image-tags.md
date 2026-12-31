---
title: Image tags
weight: 10
---

# Image tags

Images are published to `ghcr.io/feedoraorg/feedora` for amd64 and arm64:

| Tag | Points to |
|---|---|
| `1.0.0` | That exact release |
| `1.0` | The newest release of 1.0 |
| `latest` | The newest stable release |
| `edge` | The newest commit on `main` that passed CI, amd64 only. For testing, never for normal use |
| `1.1.0-edge.345` | One `edge` build: the minor after the newest release, then the number of commits on `main`, so a later build has a higher number. Feedora reports it as its version |

`compose.yaml` follows `latest`. To get fixes without unplanned upgrades, use a minor version such as `1.0` instead. Pre-releases such as `1.1.0-rc.1` get only their own tag.

## The signed-in browser's image

`ghcr.io/feedoraorg/feedora-browser` has the same release tags (`1.0.0`, `1.0`, `latest`). Always use the same tag as Feedora's, `edge` with `edge`, and update both together.

Its stable tags are also rebuilt whenever Debian ships a newer Chromium, with a fixed tag for each rebuild, such as `1.0.0-20270304` for one made on 4 March 2027. Its `edge` follows `main`, with a numbered tag only for the builds where its own files or Chromium changed.
