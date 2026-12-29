### Fixed

- An AI answer damaged on its way, or that the provider ends with an error, is refused instead of stored as if it were whole.
- A provider that reports a rate limit, a refused key or a spent credit inside its answer, as OpenRouter can, is paused or named as it should.
- A provider that keeps a connection open without writing no longer blocks other AI work without end.
- Usage keeps a cost the provider sends without token counts, and counts a model's reasoning in its estimates.
