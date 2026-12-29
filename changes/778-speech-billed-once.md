### Fixed

- An audio digest whose speech breaks off mid-way is no longer sent again by itself, which could be billed up to four times. Retry goes on from the part that failed, instead of paying for the whole audio again.
- An audio digest cancelled while it waits for its turn sends nothing to the provider.
- Speech that can't be played is refused at its first part, and never kept as a voice's preview.
