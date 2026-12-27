# SPDX-License-Identifier: AGPL-3.0-only

"""The threads that run CPU-bound work off the event loop.

These threads never touch the database: the loop reads their inputs and
writes their results. Download database copies it on a worker thread, on a
connection of its own, and request reads that grow with the archive run on the
read threads of `core.db.ReadThreads`.
"""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial

# Embedding, and later ranking retrain and rescoring. onnxruntime runs on its own
# two threads (embeddings/embedder.py) and releases the GIL while it computes.
_embedding = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embedding")
# Feed parsing and text extraction. They hold the GIL for nearly all their work,
# so a second thread would add no throughput.
_parsing = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parsing")


async def on_parsing_thread[**P, T](
    function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_parsing, partial(function, *args, **kwargs))


_embedding_jobs = 0


async def on_embedding_thread[**P, T](
    function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    global _embedding_jobs
    loop = asyncio.get_running_loop()
    _embedding_jobs += 1
    try:
        return await loop.run_in_executor(
            _embedding, partial(function, *args, **kwargs)
        )
    finally:
        _embedding_jobs -= 1


def embedding_thread_busy() -> bool:
    """Whether the embedding thread has a job, running or waiting."""
    return _embedding_jobs > 0
