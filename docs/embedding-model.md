---
title: Embedding model
weight: 6
---

# Embedding model

A small AI model runs on your server and understands what each article is about. Nothing leaves your machine for this, and it needs no AI provider.

The model turns the text of an article into a list of numbers, called a vector. Two articles about the same thing get close numbers, even with different words or in different languages. Feedora compares these numbers to:

- merge the articles about the same story;
- sort new articles into your topics;
- put what is most relevant to you first;
- search by meaning;
- find more articles like one you read;
- find what is trending, and group the articles of a digest by theme.

It learns from you. Add or remove a topic on an article, or give a thumbs up or down, and the next articles are sorted accordingly.

## The model

Feedora uses Granite Embedding 97M Multilingual R2, an open model by IBM (Apache License 2.0). It runs on the processor and needs no graphics card. On a small server with 4 cores, the model processes about 2 new articles per second, in the background.

Feedora downloads it once, about 120 MB, from Hugging Face into `/data/models/`, when there is a first article to read. It always takes the same version, and checks the files before using them (SHA-256).

If the download fails, the System page says so. Feedora tries again after 1 minute, then waits twice as long each time, up to 6 hours. Everything else works meanwhile.

## When the model changes

The model changes when you set another one, and it can change with a Feedora update. The old numbers can't be compared with the new ones, so Feedora no longer sorts new articles, and the System page tells you. Everything else keeps working.

Delete the old numbers, then restart Feedora. It reads every article again, newest first:

```sh
docker exec -it feedora feedora reset-embeddings
docker restart feedora
```

## Check the ranking

This command shows how well the Most relevant order works for you:

```sh
docker exec -it feedora feedora ranking-quality
```

For each of the last 8 weeks, it prints how many stories you read among the top 10%, how many among all of them, and the ratio of the two. Stories you opened before Feedora ranked them are left out. A ratio of 1.5x or more means that Most relevant puts what you read first.

## Use another model

This is not recommended for most people. The built-in model offers the best balance of quality, speed and memory, and the others are less tested. Larger models take more time and memory:

| Model | Time per article | Memory |
|---|---|---|
| Built-in model | 1x | about 450 MB |
| EmbeddingGemma 300M | about 7x | about 1.5 GB |
| Qwen3 Embedding 0.6B | about 20x | about 1.5 GB |

If you still want to try, most text embedding models published in the ONNX format work. The settings for EmbeddingGemma and Qwen3 Embedding are ready at the end of this page.

1. Put these files in a folder that Feedora can read, such as `/data/models/gemma/`:

   - `model.onnx`: the model. If its weights are in a second file, such as `model_quantized.onnx_data`, add that file and keep its name;
   - `tokenizer.json`: its tokenizer;
   - `feedora-model.toml`: [its settings](#the-settings-file).

   This command copies a folder named `gemma` there. Use real files, not symbolic links:

   ```sh
   docker cp gemma feedora:/data/models/
   ```

2. If you don't know the model's thresholds, let Feedora find them. Do it before you change the model, once `feedora-model.toml` has its other keys:

   ```sh
   docker exec -it feedora feedora model-thresholds /data/models/gemma
   ```

   It prints the `[thresholds]` part of `feedora-model.toml`. Paste it at the end of the file, in place of any `[thresholds]` part already there, then copy the folder again as in step 1. Leave out the lines that start with `feedora:`, which only show the progress.

   The command runs both models on your server, without an AI provider, and compares how they see up to 300 of your articles. It changes nothing. You need at least 100 articles. It takes a few minutes, or more than an hour with a large model on a small server.

   If a line says `uncertain`, too few of your articles were close enough to find a good value. You can use it, then [adjust it](#the-settings-file) if needed. Or keep your current model for now, and run the command again when you have more articles.

3. In `compose.yaml`, add this to the `feedora` service:

   ```yaml
       environment:
         FEEDORA_EMBEDDING_MODEL: /data/models/gemma
   ```

4. Start Feedora with the new model, then [delete the old numbers](#when-the-model-changes):

   ```sh
   docker compose up -d
   ```

If the model can't be used, Feedora doesn't start, or the System page says why.

To go back to the built-in model, remove the variable and do step 4 again.

### The settings file

`feedora-model.toml` describes the model. You need every key. The values are on the model's page, or in its files `1_Pooling/config.json` and `config_sentence_transformers.json`.

| Key | What it is |
|---|---|
| `name` | The name shown on the System page |
| `dimension` | How many numbers the model gives for a text |
| `output` | The model's output to read, such as `last_hidden_state` or `sentence_embedding` |
| `pooling` | How this output becomes one vector: `cls` (the first token's), `last` (the last token's), `mean` (the average), or `none` if it already is one vector |
| `normalize` | `true` gives every vector the same length, as most models expect |
| `max_tokens` | How much of an article is read, in tokens. It must be a multiple of `chunk_tokens` |
| `chunk_tokens` | How many tokens are read at once, at most what the model accepts. 512 keeps the memory low |
| `article_prefix` | The text that the model expects before an article, or `""` |
| `search_prefix` | The text that the model expects before a search, or `""` |

The `[thresholds]` part says how close two texts must be. Each model has its own scale. You can change these values later: restart Feedora to apply them.

| Key | What happens when two texts are this close |
|---|---|
| `same_story` | An article joins a story. Raise it if Feedora groups unrelated articles, lower it if you see the same news twice |
| `story_floor` | The article must also be this close to all the other articles of the story |
| `similar` | An article is named in "Why this article?" |
| `topic` | An article gets a topic, until the topic has enough examples to set its own limit |
| `close_topic` | Feedora warns you that two topics are almost the same |
| `search` | A search by meaning finds the article |
| `theme` | Two stories are in the same theme of a digest, or the same subject in Trending |

### EmbeddingGemma 300M

A model by Google, under the [Gemma Terms of Use](https://ai.google.dev/gemma/terms). Download these files from [onnx-community/embeddinggemma-300m-ONNX](https://huggingface.co/onnx-community/embeddinggemma-300m-ONNX/tree/main), 330 MB in all:

- `tokenizer.json`;
- `onnx/model_quantized.onnx`, saved as `model.onnx`;
- `onnx/model_quantized.onnx_data`.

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
same_story = 0.83
story_floor = 0.79
similar = 0.40
topic = 0.23
close_topic = 0.57
search = 0.33
theme = 0.43
```

### Qwen3 Embedding 0.6B

A model by Alibaba Cloud, under the Apache License 2.0. Download these files from [onnx-community/Qwen3-Embedding-0.6B-ONNX](https://huggingface.co/onnx-community/Qwen3-Embedding-0.6B-ONNX/tree/main), 625 MB in all:

- `tokenizer.json`;
- `onnx/model_quantized.onnx`, saved as `model.onnx`.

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

The thresholds of both models come from a few hundred news articles. For a closer match, run step 2 on your own articles.
