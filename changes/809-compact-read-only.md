### Fixed

- **Compact database** works in a read-only container, as in the website's recommended settings, when the database is larger than `/tmp`. SQLite's temporary files now go to `/data` instead of memory.
