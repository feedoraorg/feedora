# Changelog

All notable changes to Feedora are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- On first launch Feedora prints a one-time setup code in its log; it is needed to create the account. Passwords need at least 8 characters with a lowercase letter, an uppercase letter and a digit, and must differ from the username.
- Feedora keeps a copy of the database in `/data/backups` before it upgrades it, refuses to start if an upgrade fails, and refuses a database made by a newer version.
- A Docker image and a `compose.yaml` that runs it hardened: a non-root user, a read-only root filesystem, no capabilities, and a health check.
- Images published to `ghcr.io/feedoraorg/feedora`: each release for amd64 and arm64 as its version and minor version, `latest` for the newest stable release, and `edge`, amd64 only, for the newest commit that passed the tests.
- Light and dark themes that follow the system setting.
- The bundled Noto Sans font for the scripts of nearly all living languages except Chinese, Japanese and Korean, with no external font service. A page downloads only the scripts it shows.
- The Feedora logo as the browser tab icon and the home-screen icon on iPhone and iPad.
- Feedora can be installed as an app from Chrome, Edge and Android, opening in its own window with the Feedora icon, and the browser's toolbar follows the light or dark theme.
- The server serves the web app itself, compressed and with long-lived caching of its files, and sends a strict Content Security Policy that also forbids embedding Feedora in other sites.
