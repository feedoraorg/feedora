### Changed

- X accounts now need the signed-in browser's container, and are fetched at most once an hour: X's page no longer holds its posts, only scripts load them. No X account is needed, and a sign-in to X in that browser isn't used. If X's page holds its posts again, Feedora goes back to reading it directly.
### Fixed

- X accounts are fetched again: since late December, every X source failed with "X changed its page".
