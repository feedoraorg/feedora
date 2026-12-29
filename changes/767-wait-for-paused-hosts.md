### Fixed

- Articles of a site that takes no more requests for a while get their text once it answers again. Those waiting behind the refused ones used to give up without having been asked for.
- An article's page isn't asked again before the time its site set, and is asked again after any server error.
