# SPDX-License-Identifier: AGPL-3.0-only

"""One generic ONNX embedder: an article's title and text to one vector.

Everything specific to a model comes from its parameters (`model.py`) and from
what its file declares.

The text is cut at the model's max tokens and run through the model in chunks of
its chunk tokens, one at a time: attention memory and time grow with the square
of an input's length. The article's vector is the normalized mean of the chunk
vectors. It runs on the embedding thread (`core/threads.py`).
"""

import ctypes
import logging
import os
import platform
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Protocol, Self

import numpy as np
from tokenizers import CompiledTokenizer, Tokenizer

from feedora.embeddings.model import MODEL_FILE, TOKENIZER_FILE, ModelError, ModelSpec

log = logging.getLogger(__name__)

# Two of the reference hardware's four cores, leaving two for everything else.
INTRA_OP_THREADS = 2
# The input types a model may declare, as ONNX Runtime names them.
TYPES: dict[str, type[np.generic]] = {
    "tensor(int64)": np.int64,
    "tensor(int32)": np.int32,
    "tensor(float)": np.float32,
    "tensor(float16)": np.float16,
}
# The cache of a model made to write text, empty here: each chunk is whole.
CACHE = "past_key_values."
# The inputs a chunk's token ids give.
FEEDS: dict[str, Callable[[np.ndarray], np.ndarray]] = {
    "input_ids": lambda ids: ids,
    "attention_mask": np.ones_like,
    "token_type_ids": np.zeros_like,
    "position_ids": lambda ids: np.arange(ids.shape[1])[None, :],
}
# Text past this many characters a token can't reach max tokens: no tokenizer
# averages that many, so longer pages aren't tokenized only to be cut.
MAX_CHARS_PER_TOKEN = 16


class _Declared(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def type(self) -> str: ...
    @property
    def shape(self) -> Sequence[int | str | None]: ...


class Session(Protocol):
    """What the embedder uses of an `onnxruntime.InferenceSession`."""

    def get_inputs(self) -> Sequence[_Declared]: ...

    def get_outputs(self) -> Sequence[_Declared]: ...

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
        # The inputs each chunk fills, with their type, and those always empty.
        self.inputs: dict[str, type[np.generic]] = {}
        self.empty: dict[str, np.ndarray] = {}
        self._read_inputs()
        self._check_output()

    def _read_inputs(self) -> None:
        unsupported = []
        for declared in self.session.get_inputs():
            kind = TYPES.get(declared.type)
            if kind is not None and declared.name in FEEDS:
                self.inputs[declared.name] = kind
            elif kind is not None and declared.name.startswith(CACHE):
                # One text, no token before it: what isn't a fixed size is 0.
                sizes = [d if isinstance(d, int) else 0 for d in declared.shape[1:]]
                self.empty[declared.name] = np.zeros([1, *sizes], kind)
            else:
                unsupported.append(declared.name)
        if unsupported:
            raise ModelError(
                f"unsupported model inputs: {', '.join(sorted(unsupported))}"
            )

    def _check_output(self) -> None:
        outputs = {o.name: o for o in self.session.get_outputs()}
        output = outputs.get(self.spec.output)
        if output is None:
            # A text-writing model also returns its cache, one output a layer.
            names = [name for name in outputs if not name.startswith("present")]
            raise ModelError(
                f"the model has no {self.spec.output} output, only {', '.join(names)}"
            )
        # Checked here when the model declares them, else at the first chunk.
        if output.shape:
            self._check_axes(len(output.shape))
            size = output.shape[-1]
            if isinstance(size, int):
                self._check_size(size)

    def _check_axes(self, axes: int) -> None:
        if axes != (2 if self.spec.pooling == "none" else 3):
            gives = {2: "one vector per text", 3: "one vector per token"}.get(
                axes, f"{axes} axes"
            )
            raise ModelError(
                f"the {self.spec.output} output gives {gives}, which doesn't fit"
                f' pooling "{self.spec.pooling}"'
            )

    def _check_size(self, size: int) -> None:
        if size != self.spec.dimension:
            raise ModelError(
                f"the model gives {size} dimensions, its parameters say"
                f" {self.spec.dimension}"
            )

    @classmethod
    def load(cls, folder: Path, spec: ModelSpec) -> Self:
        """Raises ModelError, saying why, for a model that can't be used."""
        # Its official builds send usage events to Microsoft unless this is set
        # before the library starts.
        os.environ["ORT_DISABLE_TELEMETRY"] = "1"
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = INTRA_OP_THREADS
        # Without the arena, each chunk's memory goes back once it is done, at no
        # speed cost.
        options.enable_cpu_mem_arena = False
        with _explained(f"{TOKENIZER_FILE} can't be read"):
            tokenizer = Tokenizer.from_file(str(folder / TOKENIZER_FILE))
        with _explained(f"{MODEL_FILE} can't be loaded"):
            session = ort.InferenceSession(
                str(folder / MODEL_FILE), options, providers=["CPUExecutionProvider"]
            )
        embedder = cls(spec, tokenizer, session)
        # What only a run shows fails here, before any article.
        with _explained("the model can't embed a word"):
            embedder.embed("a", None)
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
        """The L2-normalized float32 vector of one article, or of a topic's
        definition, which is averaged with article vectors."""
        content = f"{title}\n\n{text}" if text else title
        return self._vector(self.spec.article_prefix, content)

    def embed_query(self, text: str) -> np.ndarray:
        """The L2-normalized float32 vector of a search query."""
        vector = self._vector(self.spec.search_prefix, text)
        release_memory()
        return vector

    def _vector(self, prefix: str, content: str) -> np.ndarray:
        ids = self.tokens(prefix, content)
        chunks = [
            self._chunk_vector(ids[start : start + self.body_tokens])
            # An empty input is one chunk of special tokens.
            for start in range(0, max(len(ids), 1), self.body_tokens)
        ]
        return _normalized(np.mean(chunks, axis=0)).astype(np.float32)

    def tokens(self, prefix: str, content: str) -> list[int]:
        """The input's tokens that count, without special tokens."""
        content = content[: self.spec.max_tokens * MAX_CHARS_PER_TOKEN]
        ids = self.tokenizer.encode(prefix + content, add_special_tokens=False).ids
        chunks = self.spec.max_tokens // self.spec.chunk_tokens
        return ids[: chunks * self.body_tokens]

    def _chunk_vector(self, body: list[int]) -> np.ndarray:
        ids = np.array([[*self.head, *body, *self.tail]], dtype=np.int64)
        given = {name: FEEDS[name](ids).astype(t) for name, t in self.inputs.items()}
        (output,) = self.session.run([self.spec.output], given | self.empty)
        self._check_axes(output.ndim)
        self._check_size(output.shape[-1])
        rows = output[0].astype(np.float32, copy=False)
        match self.spec.pooling:
            case "none":
                vector = rows
            case "cls":
                vector = rows[0]
            case "last":
                vector = rows[-1]
            case "mean":
                vector = rows.mean(axis=0)
        return _normalized(vector) if self.spec.normalize else vector


@contextmanager
def _explained(problem: str) -> Generator[None]:
    """A library's error as a ModelError."""
    try:
        yield
    except ModelError:
        raise
    except Exception as e:
        raise ModelError(f"{problem}: {e}") from e


def _special_tokens(tokenizer: CompiledTokenizer) -> tuple[list[int], list[int]]:
    """The special tokens the tokenizer puts before and after a text."""
    plain = tokenizer.encode("a", add_special_tokens=False).ids
    full = tokenizer.encode("a", add_special_tokens=True).ids
    for start in range(len(full) - len(plain) + 1):
        if full[start : start + len(plain)] == plain:
            return full[:start], full[start + len(plain) :]
    raise ModelError("the tokenizer's special tokens change the text's own tokens")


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
