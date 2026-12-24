### Changed

- Another embedding model (`FEEDORA_EMBEDDING_MODEL`) can be most text embedding models with an ONNX version, EmbeddingGemma and Qwen3-Embedding among them. Everything specific to the model is in its `feedora-model.toml`: the output to read, how to pool it, the texts put before articles and searches, and the similarity thresholds of stories, topics, search, digest themes and Trending. A file in the earlier format needs the new keys: Feedora doesn't start without them and names those missing. The built-in model and its vectors don't change.

### Fixed

- Replacing an embedding model's weights is noticed when they are in a file of their own, such as `model.onnx_data`.
