### Fixed
- Adding a Reddit address no longer asks Reddit for a dozen guessed feed addresses (Reddit's feeds have ended, and it answered with "too many requests"): a refused Reddit page leads to the browser at once. Any site that answers "too many requests" ends the search for its feed.
- A translation that fails because no Text generation model is set up links to AI providers and AI models instead of offering Retry.
- The first digest estimate of a model whose thinking is off by default (such as Gemini 2.5 Flash-Lite on OpenRouter) is no longer about 2.5 times its cost, once Test connection has run again.

### Changed
- The model list leaves out OpenRouter's `:batch` models, which answer only later through its Batch API. Run Test connection again to refresh the list.
