"""One generic ONNX embedder: an article's title and text to one vector.

The text is cut at the model's max tokens and run through the model in chunks of
its chunk tokens, one at a time: attention memory and time grow with the square
of an input's length. The article's vector is the normalized mean of the chunk
vectors. It runs on the embedding thread (`core/threads.py`).
"""

import ctypes
import logging
import os
import platform
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol, Self

import numpy as np
from tokenizers import CompiledTokenizer, Tokenizer

from feedora.embeddings.model import MODEL_FILE, TOKENIZER_FILE, ModelError, ModelSpec

log = logging.getLogger(__name__)

# Two of the reference hardware's four cores, leaving two for everything else.
INTRA_OP_THREADS = 2
OUTPUT = "last_hidden_state"
# Text past this many characters a token can't reach max tokens: no tokenizer
# averages that many, so longer pages aren't tokenized only to be cut.
MAX_CHARS_PER_TOKEN = 16


class _Named(Protocol):
    @property
    def name(self) -> str: ...


class Session(Protocol):
    """What the embedder uses of an `onnxruntime.InferenceSession`."""

    def get_inputs(self) -> Sequence[_Named]: ...

    def get_outputs(self) -> Sequence[_Named]: ...

    def run(
        self, output_names: list[str], input_feed: dict[str, np.ndarray]
    ) -> Sequence[Any]: ...


class Embedder:
    def __init__(self, spec: ModelSpec, tokenizer: Tokenizer, session: Session) -> None:
        self.spec = spec
        # The whole text is tokenized: it is cut here, by chunks.
        tokenizer.truncation = None
        tokenizer.padding = None
        self.tokenizer = tokenizer.compile()
        self.head, self.tail = _special_tokens(self.tokenizer)
        if spec.pooling == "cls" and not self.head:
            raise ModelError("cls pooling needs a tokenizer that puts a token first")
        self.body_tokens = spec.chunk_tokens - len(self.head) - len(self.tail)
        if self.body_tokens < 1:
            raise ModelError(
                f"chunk_tokens ({spec.chunk_tokens}) leaves no room beside the "
                f"{len(self.head) + len(self.tail)} special tokens"
            )
        self.session = session
        self.inputs = [i.name for i in session.get_inputs()]
        if unknown := set(self.inputs) - {
            "input_ids",
            "attention_mask",
            "token_type_ids",
        }:
            raise ModelError(f"unsupported model inputs: {', '.join(sorted(unknown))}")
        output = next((o for o in session.get_outputs() if o.name == OUTPUT), None)
        if output is None:
            raise ModelError(f"the model has no {OUTPUT} output")
        # Checked here when the model declares its size, else at the first chunk.
        size = getattr(output, "shape", [None])[-1]
        if isinstance(size, int) and size != spec.dimension:
            raise _wrong_size(size, spec.dimension)

    @classmethod
    def load(cls, folder: Path, spec: ModelSpec) -> Self:
        # Its official builds send usage events to Microsoft unless this is set
        # before the library starts.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = INTRA_OP_THREADS
        # Without the arena, each chunk's memory goes back once it is done, at no
        # speed cost.
        options.enable_cpu_mem_arena = False
        embedder = cls(
            spec,
            Tokenizer.from_file(str(folder / TOKENIZER_FILE)),
            ort.InferenceSession(
                str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"]
            ),
        )
        # The tokenizer's JSON parsing leaves about 150 MB to give back.
        release_memory()
        return embedder

    def embed_batch(self, articles: Iterable[tuple[str, str | None]]) -> np.ndarray:
        """One float32 row per (title, text); None or "" for a title-only item."""
        vectors = [self.embed(title, text) for title, text in articles]
        release_memory()
        return (
            np.stack(vectors)
            if vectors
            else np.zeros((0, self.spec.dimension), np.float32)
        )

    def embed(self, title: str, text: str | None) -> np.ndarray:
        """The L2-normalized float32 vector of one article."""
        ids = self.tokens(title, text)
        chunks = [
            self._chunk_vector(ids[start : start + self.body_tokens])
            # An empty input is one chunk of special tokens.
            for start in range(0, max(len(ids), 1), self.body_tokens)
        ]
        return _normalized(np.mean(chunks, axis=0)).astype(np.float32)

    def tokens(self, title: str, text: str | None) -> list[int]:
        """The input's tokens that count, without special tokens."""
        content = f"{title}\n\n{text}" if text else title
        content = content[: self.spec.max_tokens * MAX_CHARS_PER_TOKEN]
        ids = self.tokenizer.encode(
            self.spec.prefix + content, add_special_tokens=False
        ).ids
        chunks = self.spec.max_tokens // self.spec.chunk_tokens
        return ids[: chunks * self.body_tokens]

    def _chunk_vector(self, body: list[int]) -> np.ndarray:
        ids = np.array([[*self.head, *body, *self.tail]], dtype=np.int64)
        given = {
            "input_ids": ids,
            "attention_mask": np.ones_like(ids),
            "token_type_ids": np.zeros_like(ids),
        }
        (hidden,) = self.session.run(
            [OUTPUT], {name: given[name] for name in self.inputs}
        )
        tokens = hidden[0]
        vector = tokens[0] if self.spec.pooling == "cls" else tokens.mean(axis=0)
        if vector.shape != (self.spec.dimension,):
            raise _wrong_size(vector.shape[0], self.spec.dimension)
        return _normalized(vector) if self.spec.normalize else vector


def _special_tokens(tokenizer: CompiledTokenizer) -> tuple[list[int], list[int]]:
    """The special tokens the tokenizer puts before and after a text."""
    plain = tokenizer.encode("a", add_special_tokens=False).ids
    full = tokenizer.encode("a", add_special_tokens=True).ids
    for start in range(len(full) - len(plain) + 1):
        if full[start : start + len(plain)] == plain:
            return full[:start], full[start + len(plain) :]
    raise ModelError("the tokenizer's special tokens change the text's own tokens")


def _wrong_size(size: int, dimension: int) -> ModelError:
    return ModelError(
        f"the model gives {size} dimensions, its parameters say {dimension}"
    )


def _normalized(vector: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(vector)
    return vector / norm if norm else vector


def _find_malloc_trim() -> Callable[[int], int] | None:
    # glibc keeps freed memory for later allocations; other C libraries have no
    # malloc_trim.
    if platform.libc_ver()[0] != "glibc":
        return None
    try:
        trim = ctypes.CDLL("libc.so.6").malloc_trim
    except (OSError, AttributeError):
        return None
    trim.argtypes = [ctypes.c_size_t]
    trim.restype = ctypes.c_int
    return trim


_malloc_trim = _find_malloc_trim()


def release_memory() -> None:
    """Hand freed memory back to the system: the tokenizer's parsing scratch and
    the chunks' buffers stay with the allocator otherwise."""
    if _malloc_trim is not None:
        _malloc_trim(0)
