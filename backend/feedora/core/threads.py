"""The threads that run CPU-bound work off the event loop.

Threads never touch the database's two connections: the loop reads their
inputs and writes their results. Download database copies it on a worker thread,
on a connection of its own.
"""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial

# Feed parsing and text extraction. They hold the GIL for nearly all their work,
# so a second thread would add no throughput.
_parsing = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parsing")


async def on_parsing_thread[**P, T](
    function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_parsing, partial(function, *args, **kwargs))
