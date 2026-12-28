### Changed

- A chat that would send more than 50,000 tokens asks first, once per conversation, with its size and cost, as Summarize and Translate do.
- Automatic summaries leave out an article of more than 50,000 tokens instead of sending it unasked. The System page counts them, and Summarize still offers them.
