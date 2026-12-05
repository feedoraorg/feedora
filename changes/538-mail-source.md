### Added

- **Email newsletters as sources:** add a folder of a mailbox you already have, as `imaps://user:app-password@imap.example.com/Newsletters`, and each email filed there becomes an article with its subject, sender, date and own text. Feedora only reads the folder over IMAP with TLS: it never marks, moves or deletes mail. Use an app password; providers that require their own sign-in screen, such as Outlook.com, and mail servers on the local network can't be read. Tracking pixels are removed, an email over 5 MB is skipped, and OPML export leaves mail folders out.
