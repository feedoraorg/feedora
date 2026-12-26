### Security

- A request larger than 1 MB (12 MB for an OPML import, the undo of Mark all as read and a translation made on the device) is refused before it is read. Until now, anyone who could reach Feedora could fill its memory without signing in.
- The log no longer shows what follows `?` in the addresses requested, which could hold a search or the address of a saved page.
- New files in `/data`, such as the database of a new install, can be read only by the user Feedora runs as.
