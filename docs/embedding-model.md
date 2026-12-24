---
title: Embedding model
weight: 6
---

# Embedding model

Feedora turns each article into a vector, on your machine, with Granite Embedding 97M Multilingual R2 by IBM (Apache License 2.0). The first time there is an article to embed, it downloads the model's two files (about 120 MB) from Hugging Face into `/data/models/`, from a fixed version, and checks each against its SHA-256. If the download fails, the System page says so and Feedora tries again later, after 1 minute, then twice as long each time, up to 6 hours. Everything else works meanwhile.

If the model changes, through `FEEDORA_EMBEDDING_MODEL` or a Feedora update that pins another version, while vectors of the old one exist, Feedora stops making vectors and says so. Delete the old vectors, then restart Feedora, which embeds every article again, newest first:

```sh
docker exec -it feedora feedora reset-embeddings
```

To check how well the Most relevant order ranks, print, for each of the last 8 weeks, how many of the stories that arrived you read among the top 10% and among all of them, and the ratio of the two (1.5x or more means Most relevant puts what you read first):

```sh
docker exec -it feedora feedora ranking-quality
```

## Use another model

Most text embedding models published in the ONNX format work. Larger ones take longer and more memory: next to the built-in model, EmbeddingGemma 300M needs about 7 times the time per article and Qwen3 Embedding 0.6B about 20 times, and both need about 1.5 GB of memory instead of 450 MB. If a model can't be used, Feedora doesn't start or the System page says why.

1. Put the model in a folder the container can read, such as `/data/models/gemma/`: its ONNX file as `model.onnx`, its `tokenizer.json`, and a `feedora-model.toml` (below). Weights published in a file of their own, such as `model_quantized.onnx_data`, go in the same folder under their original name. Use copies, not symbolic links.
2. If the `[thresholds]` table isn't known for the model, work it out while the current model is still in use, and add what is printed to the file:

   ```sh
   docker exec -it feedora feedora model-thresholds /data/models/gemma
   ```

   This compares up to 300 of your articles with both models, which takes minutes, or over an hour with a large model on a small machine, and changes nothing. It needs at least 100 articles with a vector and their text. A line marked uncertain rests on fewer than 5 pairs of articles.
3. Set `FEEDORA_EMBEDDING_MODEL=/data/models/gemma` and recreate the container. Feedora says that the model changed.
4. Delete the old vectors with `reset-embeddings`, above, and restart Feedora.

To go back, unset the variable and do step 4 again. The thresholds can be edited later: a restart applies them, without a reset.

### The settings file

`feedora-model.toml` holds everything specific to the model. All keys are required. The model's page, or its `1_Pooling/config.json` and `config_sentence_transformers.json`, gives the values.

| Key | What it is |
| --- | --- |
| `name` | The name shown on the System page |
| `dimension` | The size of the model's vectors |
| `output` | The model output to read, such as `last_hidden_state` or `sentence_embedding` |
| `pooling` | How that output makes one vector: `cls` (the first token's), `last` (the last token's), `mean`, or `none` when it already is one vector per text |
| `normalize` | `true` to give every vector the length 1, as most models expect |
| `max_tokens` | How much of an article counts, in tokens: a multiple of `chunk_tokens` |
| `chunk_tokens` | How many tokens go through the model at once: at most what the model accepts. 512 keeps memory low |
| `article_prefix` | Text the model expects before a document, or `""` |
| `search_prefix` | Text the model expects before a search, or `""` |

`[thresholds]` says how close two vectors must be, on the model's own scale:

| Key | Two texts that reach it |
| --- | --- |
| `same_story` | An article joins the story of its closest match. Raise it if unrelated articles are grouped, lower it if the same news shows up twice |
| `story_floor` | The article must also be this close to every other article of the story |
| `similar` | An article is named in "Why this article?" |
| `topic` | An article gets a topic, until the topic's examples set their own limit |
| `close_topic` | Two topics are so close that their editor warns |
| `search` | An article is found by a search by meaning |
| `theme` | Two stories are one theme of a digest, or one subject in Trending |

### EmbeddingGemma 300M

By Google, under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms). From [onnx-community/embeddinggemma-300m-ONNX](https://huggingface.co/onnx-community/embeddinggemma-300m-ONNX/tree/main), take `tokenizer.json`, `onnx/model_quantized.onnx` (saved as `model.onnx`) and `onnx/model_quantized.onnx_data` (330 MB in all).

```toml
name = "EmbeddingGemma 300M (int8)"
dimension = 768
output = "sentence_embedding"
pooling = "none"
normalize = true
max_tokens = 2048
chunk_tokens = 512
article_prefix = "title: none | text: "
search_prefix = "task: search result | query: "

[thresholds]
same_story = 0.84
story_floor = 0.76
similar = 0.40
topic = 0.23
close_topic = 0.57
search = 0.33
theme = 0.43
```

### Qwen3 Embedding 0.6B

By Alibaba Cloud, under the Apache License 2.0. From [onnx-community/Qwen3-Embedding-0.6B-ONNX](https://huggingface.co/onnx-community/Qwen3-Embedding-0.6B-ONNX/tree/main), take `tokenizer.json` and `onnx/model_quantized.onnx` (saved as `model.onnx`; 625 MB in all).

```toml
name = "Qwen3 Embedding 0.6B (int8)"
dimension = 1024
output = "last_hidden_state"
pooling = "last"
normalize = true
max_tokens = 2048
chunk_tokens = 512
article_prefix = ""
search_prefix = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"

[thresholds]
same_story = 0.83
story_floor = 0.78
similar = 0.55
topic = 0.21
close_topic = 0.53
search = 0.30
theme = 0.35
```

The thresholds of both were worked out with `model-thresholds` on a few hundred news articles. Run it on your own for a closer match.
