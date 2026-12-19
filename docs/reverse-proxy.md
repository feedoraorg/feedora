---
title: Reverse proxy
weight: 3
---

# Reverse proxy

Put Feedora behind your reverse proxy, which terminates TLS and forwards to port 8080. Until the 1.0 security review, keep it on a private network, for example behind a VPN. Docker publishes port 8080 on every interface of the host, past its firewall: if the proxy runs on the same host, outside Docker, change the port line to `"127.0.0.1:8080:8080"`.
