---
title: Reverse proxy
weight: 3
---

# Reverse proxy

To open Feedora over HTTPS, put it behind your reverse proxy. The proxy handles HTTPS and forwards to port 8080.

Feedora needs HTTPS on a server: browsers refuse its sign-in cookie over plain HTTP. No reverse proxy yet? See [the simple ways to get HTTPS](#without-a-reverse-proxy).

How the proxy reaches Feedora depends on where it runs:

- **On the same host, outside Docker:** nothing to change. The `compose.yaml` of the [install guide](install.md) publishes the port to the host only, and the proxy forwards to `127.0.0.1:8080`.

- **In Docker on the same host:** put Feedora on the proxy's Docker network too, and forward to `feedora:8080`. Here that network is named `proxy`. The `ports` lines can go.

  ```yaml
  services:
    feedora:
      networks:
        - default
        - proxy

  networks:
    proxy:
      external: true
  ```

  Keep `default`: Feedora reaches the [signed-in browser](signed-in-browser.md) there. Leave `feedora-browser` off the proxy's network, as its ports have no password.

- **On another machine:** publish the port on every interface of the host. Docker opens it past the host's firewall, so do this only on a network you trust:

  ```yaml
      ports:
        - "8080:8080"
  ```

The proxy should pass on the `Host` header. If it can't, set [`FEEDORA_PUBLIC_URL`](configuration.md).

## Without a reverse proxy

On the machine that runs Feedora, you don't need one: open `http://localhost:8080`. To open it from your phone or another computer, here are two simple ways to get HTTPS.

### Tailscale: private, without a domain

[Tailscale](https://tailscale.com) connects your own devices in a private network. Feedora stays off the internet.

1. Install Tailscale on the server and on the devices you read from, with the same account.
2. On the server, run:

   ```sh
   sudo tailscale serve --bg 8080
   ```

   The first time, it can ask you to turn on HTTPS for your network.

3. Open the address it prints, such as `https://server.your-network.ts.net`. It still works after a restart.

### Caddy: with your own domain

[Caddy](https://caddyserver.com) is a reverse proxy that gets its HTTPS certificate by itself. Point your domain to the server and open its ports 80 and 443. Anyone can then reach the sign-in page, so choose a strong password.

This `compose.yaml` replaces the one of the install guide. Put your domain in place of `feedora.example.com`, then run `docker compose up -d`:

```yaml
services:
  feedora:
    image: ghcr.io/feedoraorg/feedora:latest
    container_name: feedora
    restart: unless-stopped
    networks:
      - default
      - proxy
    volumes:
      - data:/data

  caddy:
    image: caddy:2
    restart: unless-stopped
    command: caddy reverse-proxy --from feedora.example.com --to feedora:8080
    networks:
      - proxy
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - caddy-data:/data

networks:
  proxy:

volumes:
  data:
  caddy-data:
```

### Without HTTPS, on your home network

Feedora can also work over plain HTTP. Your password and your session then cross the network without encryption: anyone on it can read them. Do this only on a home network you trust, never on a VPS: Docker opens the port past the server's firewall.

1. In `compose.yaml`, add the `environment` lines to the `feedora` service, and replace its `ports` lines with these:

   ```yaml
       environment:
         FEEDORA_ALLOW_HTTP: 1
       ports:
         - "8080:8080"
   ```

   If you set `FEEDORA_PUBLIC_URL`, remove it.

2. Run `docker compose up -d`, then open `http://your-server:8080`.

Over HTTP, browsers don't let Feedora copy or share, don't install it as an app, and don't offer their built-in translation.

To go back to HTTPS, undo both changes, then change your password: someone may have read the old one.
