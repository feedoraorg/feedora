### Fixed

- An AI provider's answer is read when a character comes cut in two, such as an emoji sent in halves, or when its usage is impossible. Its model list opens too when a model has a value that can't be read.
- A digest's audio that comes in a format Feedora can't join fails with that reason, and Feedora stays responsive meanwhile.
- An address that no URL can have, such as `http://[::1`, is refused with the reason, also in an OPML file, instead of a server error.
- One value X, Facebook or YouTube sends in another form no longer stops the whole source.
- What an AI answer used counts under Settings > AI also when its article or provider is deleted while it is written.
