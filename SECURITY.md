# Security

## Report a vulnerability

Please don't open a public issue. Report it privately instead:

- on GitHub, with [Report a vulnerability](https://github.com/feedoraorg/feedora/security/advisories/new), or
- by email, to contact@feedora.org.

Say which version you run (System page, or the image's tag), what an attacker could do, and the steps that show it. Leave out your own passwords, API keys and private feed addresses.

Feedora is maintained by one person, so an answer can take a few days. A confirmed problem is fixed in a new release, and its advisory credits you unless you prefer otherwise.

## Supported versions

Only the latest release gets fixes. [Update](docs/install.md#update) before you report, if you can.

## What counts

Feedora is a personal, self-hosted app, with one account, open over HTTPS. Worth reporting, for example:

- reading or changing data without signing in, or from another site the user visits;
- a feed, page, email or AI answer that runs code in the app or on the server;
- a source that makes Feedora reach an address on the server's private network;
- a password, an API key or a private address shown in the logs or sent to the wrong server.

Known and accepted, and explained in the guides: plain HTTP once [`FEEDORA_ALLOW_HTTP`](docs/configuration.md) is set, anyone who can read `/data`, and what the optional [signed-in browser](docs/signed-in-browser.md) can reach on its network.
