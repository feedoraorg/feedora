---
title: Reverse proxy
weight: 3
---

# Reverse proxy

To open Feedora over HTTPS, put it behind your reverse proxy. The proxy handles HTTPS and forwards to port 8080.

Docker publishes port 8080 on every interface of the host, past its firewall. If the proxy runs on the same host, outside Docker, change the port line so that only the host can reach it:

```yaml
    ports:
      - "127.0.0.1:8080:8080"
```

The proxy should pass on the `Host` header. If it can't, set [`FEEDORA_PUBLIC_URL`](configuration.md).
