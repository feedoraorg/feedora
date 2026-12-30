### Fixed

- The setup code shows in the log at every log level, so an account can also be created with `ERROR` or `CRITICAL`.
- A wrong proxy address or a damaged `secret.key` stops Feedora before the database is upgraded, not after.
- Putting the first `secret.key` back no longer asks for the AI provider keys and mail passwords again.
- When Feedora can't write to its data folder, or has too little room to copy the database before an upgrade, the log says so more clearly.
