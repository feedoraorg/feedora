### Fixed

- After the server's clock was ahead and then corrected, sources are fetched again at their usual interval instead of waiting until the wrong time comes round, Refresh all included.
- A failed download of the embedding model is tried again after a growing wait, as meant, instead of each time new articles arrive.
- Feedora keeps answering while the nightly housekeeping gives the space of many deleted texts back to the disk, and does it faster.
- Scores that did not change are no longer written again at each start and each retrain, which spares SD cards and SSDs.
- The start of a voice preview that a crash left on the disk is deleted by the nightly housekeeping.
