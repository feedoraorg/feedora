### Added

- `FEEDORA_ALLOW_HTTP=1` allows signing in over plain HTTP, for a home network without HTTPS. Your password can then be read on that network. The [reverse proxy guide](docs/reverse-proxy.md) first shows two simple ways to get HTTPS: Tailscale and Caddy.

### Changed

- `compose.yaml` publishes port 8080 to the machine itself only (`127.0.0.1:8080:8080`). If your reverse proxy runs on another machine, or reaches Feedora through the host's address, keep `8080:8080`: see the [reverse proxy guide](docs/reverse-proxy.md). Nothing changes until you edit your own file.

### Fixed

- Opened over plain HTTP on a server, the sign-in and setup pages say to use HTTPS, or `localhost` on the machine itself. The browser refuses the sign-in cookie there, so the form led back to itself without saying why.
