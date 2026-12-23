---
title: Install
weight: 1
---

# Install

Feedora runs as one Docker container with Docker Compose, on Docker Engine 20.10.10 or later. Save this as `compose.yaml` (it is also in the repository):

```yaml
services:
  feedora:
    image: ghcr.io/feedoraorg/feedora:latest
    container_name: feedora
    restart: unless-stopped
    ports:
      - "8080:8080"
    volumes:
      - data:/data

volumes:
  data:
```

Then start it with `docker compose up -d`, and open the setup page with the one-time code from `docker logs feedora`. Nothing needs to be set: the time zone comes from your browser when you create the account.

Feedora listens on port 8080. The image runs as a non-root user and holds no setuid or setgid file; Feedora writes only to `/data`. `docker build -t ghcr.io/feedoraorg/feedora:latest .` builds the image from a checkout instead.
