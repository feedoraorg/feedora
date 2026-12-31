---
title: Configuration
weight: 2
---

# Configuration

Nothing needs to be set. These environment variables are optional: add the ones you need under `environment:` in `compose.yaml`. Everything else is a setting in the app.

| Variable | Default | Purpose |
|---|---|---|
| `FEEDORA_PUBLIC_URL` | unset | The URL you open Feedora at, such as `https://feedora.example.com`. Set it if your reverse proxy doesn't pass on the `Host` header. Feedora then accepts changes only from pages at this address |
| `FEEDORA_ALLOW_HTTP` | unset | `1` allows signing in over plain HTTP, on a [home network without HTTPS](reverse-proxy.md#without-https-on-your-home-network) |
| `FEEDORA_SECRET_KEY` | unset: Feedora generates `/data/secret.key` | Encrypts the AI provider keys and mail folder passwords stored in the database. If set, at least 32 characters, such as the output of `openssl rand -base64 32` |
| `HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` | unset | An outbound proxy for Feedora's requests, an `http://` or `https://` address. SOCKS proxies aren't supported. If your AI server is on your network, list its host in `NO_PROXY`, such as `localhost,ollama`: otherwise the proxy receives the articles sent to it. The [signed-in browser](signed-in-browser.md) and mail folders don't use the proxy |
| `FEEDORA_FALLBACK_USER_AGENT` | a current Chrome on Windows | The browser User-Agent used for sites without a feed and for those that refuse feed readers; `none` to never use one |
| `FEEDORA_BROWSER_URL` | `http://feedora-browser:4444` | The WebDriver address of the signed-in browser ([Signed-in browser](signed-in-browser.md)) |
| `TZ` | unset: the Time zone setting | The IANA time zone for schedules and dates, such as `America/New_York`. Feedora takes your browser's when you create the account, and you can change it in Settings › Appearance & language. `TZ` overrides that setting. The signed-in browser runs in the same zone |
| `FEEDORA_EMBEDDING_MODEL` | unset: the built-in model | The folder of [another embedding model](embedding-model.md#use-another-model) |
| `FEEDORA_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |

## The secret key

The secret key encrypts your AI provider keys and the passwords of your [mail folders](email-newsletters.md). On its first start, Feedora creates one and keeps it in `/data/secret.key`, readable only by its user.

To keep it out of `/data`, copy the file's content into `FEEDORA_SECRET_KEY`, then run `docker compose up -d`. The variable wins over the file. Once Settings › AI still shows your providers without asking for their keys, delete the file.

If the key changes or is lost, Feedora can no longer read what it encrypted. The System page says so. If you have a copy of the key, put it back and restart Feedora. Otherwise, enter each provider's key and each mail folder's address again.

## The name sites see

Feedora tells the sites whose feeds it reads its name, `Feedora/<version>`. For pages without a feed and for some sites, it uses a browser's User-Agent instead. Every site still sees your server's IP address.

Some sites refuse every client that isn't a browser (they answer 403). When a feed does, Feedora asks once more with a browser's User-Agent. If that works, it keeps reading that source this way: its feed, and its articles on the same site, never another site. The System page says which sources are read as a browser.

`FEEDORA_FALLBACK_USER_AGENT` sets another User-Agent. With `none`, Feedora always uses its own name, and sites that refuse it can't be added.
