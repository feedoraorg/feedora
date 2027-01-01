### Changed

- **Prefer this browser's translator** says when a translation can still cost: the Text generation model translates what the browser can't.

### Fixed

- Translating an article that declares no language, when the browser finds it is already in the language asked for, asks first. Before, it went to the AI model, at its price.
- On Automatic, AI answers no longer switch to English after a start on which the interface's own language couldn't load.
- An answer in an article's chat keeps the language it was written in, for the font and screen readers, when the AI output language changes later.
- New articles from feeds and pages in Traditional Chinese show in the Traditional font. Before, their language was kept as Chinese alone, shown in the Simplified one.
- **Listen** reads Chinese, Japanese and Korean in shorter parts, as it does other languages: some voices stop after about 15 seconds.
