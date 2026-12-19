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
