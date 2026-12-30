# Changelog notes

A pull request whose change users would notice adds a note here instead of editing `CHANGELOG.md`. Every pull request adding its entry at the top of `CHANGELOG.md` made each merge conflict with the others still open; a file of its own never does.

The note is named after the pull request's branch, a few lowercase words joined by hyphens (`changelog-notes.md` for the branch `changelog-notes`), and is written as `CHANGELOG.md` writes a version: one or more of the sections `### Added`, `### Changed`, `### Deprecated`, `### Removed`, `### Fixed` and `### Security`, each with its `- ` entries and no blank line between them.

```markdown
### Added

- **Today** in the sidebar, under Stream, with its unread count: the articles published in the last 24 hours.

### Fixed

- A digest written while the app was in the background no longer says Feedora can't be reached.
```

A later pull request that changes the same feature before a release edits that note.

CI checks every note's form, and the entries still under "Unreleased" in `CHANGELOG.md`: `python3 .github/changelog.py check`. A release gathers them into `CHANGELOG.md` under its version and deletes them: `python3 .github/changelog.py release 0.7.0` (today's date, or give it after the version). Each section lists the notes by name, then any entries left under "Unreleased"; the release pull request then reads and edits the version's entries as a whole.
