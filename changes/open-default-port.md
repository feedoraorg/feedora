### Changed

- The Compose file opens port 7755 to other machines (it was `127.0.0.1:7755`, this machine only), so a reverse proxy on another machine works without changing it. On a server reachable from the internet, [close the port](https://feedora.org/docs/reverse-proxy/#close-the-port-on-a-public-server). If you keep your current file, nothing changes.
