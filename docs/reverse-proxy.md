---
title: Reverse proxy
weight: 3
---

# Reverse proxy

To sign in from your phone or another computer, browsers need HTTPS. A reverse proxy gives it to Feedora.

You don't have one? See [the other ways](#without-a-reverse-proxy).

## With your reverse proxy

Where does your proxy run?

### On the same machine, without Docker

Forward to `127.0.0.1:7755`. There is nothing to change in Feedora, except on a server reachable from the internet: [close its port](#close-the-port-on-a-public-server).

### On the same machine, in Docker

1. In `compose.yaml`, add Feedora to your proxy's network, named `proxy` here:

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

2. Remove the `ports` lines, then run `docker compose up -d`.
3. In your proxy, forward to `feedora:7755`.

If you use the [signed-in browser](signed-in-browser.md), don't add `feedora-browser` to this network: its ports have no password.

### On another machine

Forward to port 7755 of the machine that runs Feedora. If the `ports` line of your `compose.yaml` starts with `127.0.0.1:`, as in version 1.0.0, remove that part and run `docker compose up -d`.

Do this only on a network you trust: between the two machines, the connection is not encrypted.

### Close the port on a public server

Docker opens port 7755 to every machine that can reach this one, even if a firewall such as `ufw` blocks it. On a server reachable from the internet, such as a VPS, anyone could then open your sign-in page without going through your proxy.

If your proxy or Tailscale runs on that same server, keep the port for it alone:

1. In `compose.yaml`, replace the `ports` lines with these:

   ```yaml
       ports:
         - "127.0.0.1:7755:7755"
   ```

2. Run `docker compose up -d`.

Use Docker 28 or later for this: with an older version, other machines on the same local network can still reach the port. If your proxy runs in Docker, there are no `ports` lines, so the port is already closed.

### What Feedora needs from it

- **A domain or subdomain of its own**, such as `https://feedora.example.com`. An address such as `https://example.com/feedora` doesn't work.
- **The `Host` header**, with the port if it isn't 443. If you can't sign in, check this first. If your proxy can't pass it on, set [`FEEDORA_PUBLIC_URL`](configuration.md).
- **WebSocket**, only for the window of the [signed-in browser](signed-in-browser.md).

Caddy and Traefik do all this by themselves. With nginx, add these lines:

```nginx
location / {
    proxy_pass http://127.0.0.1:7755;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

## Without a reverse proxy

### Tailscale: private, without a domain

[Tailscale](https://tailscale.com) connects your own devices in a private network. Feedora stays off the internet: on a VPS, [close its port](#close-the-port-on-a-public-server) first.

1. Install Tailscale on the server and on your devices, with the same account.
2. On the server, run this. The first time, it can ask you to turn on HTTPS:

   ```sh
   sudo tailscale serve --bg 7755
   ```

3. Open the address it prints, such as `https://server.your-network.ts.net`.

### Caddy: with your own domain

[Caddy](https://caddyserver.com) is a reverse proxy that sets up HTTPS by itself. Your sign-in page is then on the internet, so choose a strong password.

1. Point your domain to the server, and open its ports 80 and 443.
2. In your `compose.yaml`, remove the `ports` lines of `feedora`, then add these lines, with your domain in place of `feedora.example.com`. Where a name such as `services:` is already there, add what is under it. Keep everything else, `volumes` above all: your data is there.

   ```yaml
   services:
     feedora:
       networks:
         - default
         - proxy

     caddy:
       image: caddy:2
       restart: unless-stopped
       command: caddy reverse-proxy --from feedora.example.com --to feedora:7755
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
     caddy-data:
   ```

3. Run `docker compose up -d`, then open your domain.

### Without HTTPS, on your home network

Over plain HTTP, anyone on your network can read your password. Do this only on a home network you trust, never on a VPS.

1. In `compose.yaml`, add these lines to the `feedora` service:

   ```yaml
       environment:
         FEEDORA_ALLOW_HTTP: 1
   ```

2. If you set `FEEDORA_PUBLIC_URL`, remove it. If the `ports` line starts with `127.0.0.1:`, as in version 1.0.0, remove that part.
3. Run `docker compose up -d`, then open `http://your-server:7755`.

Copy, share, installing the app and the browser's own translation don't work over HTTP.

If you go back to HTTPS later, remove `FEEDORA_ALLOW_HTTP` and change your password.
