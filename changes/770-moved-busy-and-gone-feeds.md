### Changed

- A feed's articles are there as soon as it is added, even when its site refuses the next request.

### Fixed

- A feed that moved to another address can no longer look unchanged for good.
- A feed that redirects for a while to an address that is gone is tried again instead of being marked gone.
- **Refresh all** and **Fetch now** no longer ask a busy site again before the time it set, and a shorter fetch interval keeps to the time a feed allows.
- An answer that holds only a part of a feed counts as a failure.
