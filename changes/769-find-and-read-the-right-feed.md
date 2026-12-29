### Fixed

- Adding a page whose feed is busy or down says so instead of offering another feed of the site.
- A page's feed is found when the page names a base address for its links, and its JSON Feed when its other feed link is dead.
- The plain text of an Atom feed is kept whole when it mentions a tag such as `<button>`, and its articles take the language their entry declares.
- A feed cut short, or a JSON Feed with broken items, shows as failing instead of empty.
- Audio, video and pictures that a feed gives with relative addresses are found.
- Articles of a feed that gives several of them the same identifier are no longer taken for one.
