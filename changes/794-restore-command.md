### Added

- `feedora restore` puts a copy of the database in place. It checks the copy first, so a damaged or wrong file changes nothing, and it keeps the database and the audio that the copy replaces.

### Fixed

- The copy made before an upgrade is always of the database being upgraded, even after another one was put in its place by hand.
