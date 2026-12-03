### Added

- **A site turned off in a release:** when a site Feedora reads in its own way breaks, or may no longer be read, a release can turn it off. Its addresses are then refused, and its sources keep their articles and say "Turned off in this version"; a later version that turns it on again reads them at once. `feedora check-sites` lists such a site as `off`.
