### Changed

- Importing an OPML file keeps the names you gave your feeds in your other reader.
- The data guide says how to move from another reader, and what an export to another app leaves behind.

### Fixed

- An OPML file in an older encoding, such as ISO-8859-1, keeps its accents. Before, they were lost, in folder names and in addresses.
- A page that another reader read with its own rules is listed as not added. Before, Feedora could add the site's general feed in its place.
- A feed that moved to a new address for good is no longer added a second time from its old one.
- Feeds that an OPML file marks as commented out are left out.
- A private feed keeps its password when its site moves to https. Before, it stopped at the next fetch.
