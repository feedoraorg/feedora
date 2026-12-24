---
title: Configuration
weight: 2
---

# Configuration

These optional environment variables configure the deployment; add the ones you need under `environment:` in `compose.yaml`. Everything else is a setting in the app.

| Variable | Default | Purpose |
|---|---|---|
| `FEEDORA_PUBLIC_URL` | unset | The URL you open Feedora at, such as `https://feedora.example.com`. Optional: requests that change something must come from Feedora's own pages, which current browsers say on their own. Set it if you use an older browser and your reverse proxy doesn't pass on the `Host` header |
| `FEEDORA_SECRET_KEY` | unset: Feedora generates `/data/secret.key` | Encrypts the AI provider keys stored in the database. If set, at least 32 characters, such as the output of `openssl rand -base64 32` |
| `TZ` | unset: the Time zone setting | The IANA time zone for schedules and dates, such as `Europe/Paris`. Optional: Feedora takes your browser's when you create the account, and Settings > Appearance & language changes it; `TZ` overrides that setting. The signed-in browser runs in the same zone |
| `FEEDORA_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `FEEDORA_FALLBACK_USER_AGENT` | a current Chrome on Windows | The browser User-Agent used for the sites that refuse feed readers; `none` to never use one |
| `FEEDORA_EMBEDDING_MODEL` | unset: the built-in model | A folder holding another embedding model: `model.onnx`, `tokenizer.json` and a `feedora-model.toml` ([Use another model](embedding-model.md#use-another-model)) |
| `FEEDORA_BROWSER_URL` | `http://feedora-browser:4444` | The WebDriver address of the signed-in browser ([Signed-in browser](signed-in-browser.md)) |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | unset | An outbound proxy for all of Feedora's requests, an `http://` or `https://` address. SOCKS proxies aren't supported |

Feedora asks every site as itself, `Feedora/<version>`. Some sites answer 403 to any client that is no browser, feed readers included. When a feed does, Feedora asks it once more with a browser's User-Agent and, if that works, keeps reading that source this way: its feed, and its articles on the same site, never another site. The System page says which sources are read as a browser. `FEEDORA_FALLBACK_USER_AGENT` sets another browser's User-Agent, and `none` makes Feedora ask as itself only; those sites then can't be added.

Without `FEEDORA_SECRET_KEY`, Feedora writes 32 random bytes, in base64, to `/data/secret.key` on its first start, readable only by its user, and reuses them. To keep the secret out of `/data`, copy the file's content into `FEEDORA_SECRET_KEY`; the variable wins over the file. If the secret changes or is lost, the AI provider keys saved with it can no longer be read: Feedora says so on the System page, and each key must be entered again.
