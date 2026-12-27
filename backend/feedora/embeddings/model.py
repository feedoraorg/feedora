# SPDX-License-Identifier: AGPL-3.0-only

"""Which embedding model runs, and its parameters.

Everything specific to a model is in its parameters file: `default-model.toml` for
the built-in one. FEEDORA_EMBEDDING_MODEL can point to a folder of another model
instead: `model.onnx`, `tokenizer.json` and a `feedora-model.toml` with the same keys.
"""

import tomllib
from dataclasses import asdict, dataclass, fields
from functools import cache
from pathlib import Path
from typing import Literal, get_args

from feedora.core.jobs import ExplainedError

DEFAULT_MODEL_TOML = Path(__file__).parent / "default-model.toml"
MODEL_FILE = "model.onnx"
TOKENIZER_FILE = "tokenizer.json"
MODEL_TOML = "feedora-model.toml"

type Pooling = Literal["cls", "last", "mean", "none"]


class ModelError(ExplainedError):
    """A model folder or its parameters can't be used."""


@dataclass(frozen=True)
class Thresholds:
    """The cosine each feature compares with, on the model's own scale
    (`default-model.toml` says what each is for)."""

    # Plain cosines.
    same_story: float
    story_floor: float
    similar: float
    # Cosines of vectors taken from the archive's center.
    topic: float
    close_topic: float
    search: float
    theme: float


@dataclass(frozen=True)
class ModelSpec:
    name: str
    dimension: int
    output: str
    pooling: Pooling
    normalize: bool
    max_tokens: int
    chunk_tokens: int
    article_prefix: str
    search_prefix: str
    thresholds: Thresholds


def read_spec(path: Path, *, measured: bool = True) -> ModelSpec:
    """The parameters in the file; not `measured`, its thresholds may be missing
    and aren't read: the built-in model's stand in."""
    try:
        with path.open("rb") as f:
            values = tomllib.load(f)
    except OSError as e:
        raise ModelError(f"{path}: can't be read: {e.strerror}") from e
    except tomllib.TOMLDecodeError as e:
        raise ModelError(f"{path}: not valid TOML: {e}") from e
    if not measured:
        values["thresholds"] = asdict(default_spec().thresholds)
    return parse_spec(values, path.name)


def parse_spec(values: dict[str, object], source: str) -> ModelSpec:
    _check_keys(values, ModelSpec, source)
    for key in ("name", "output", "article_prefix", "search_prefix"):
        if not isinstance(values[key], str):
            raise ModelError(f"{source}: {key} must be a string")
    if not isinstance(values["normalize"], bool):
        raise ModelError(f"{source}: normalize must be true or false")
    for key in ("dimension", "max_tokens", "chunk_tokens"):
        value = values[key]
        # bool is an int subclass: `dimension = true` isn't a size.
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ModelError(f"{source}: {key} must be a positive whole number")
    poolings = get_args(Pooling.__value__)
    if values["pooling"] not in poolings:
        raise ModelError(f"{source}: pooling must be one of {', '.join(poolings)}")
    thresholds = _thresholds(values["thresholds"], f"{source} [thresholds]")
    spec = ModelSpec(**(values | {"thresholds": thresholds}))  # ty: ignore[invalid-argument-type]
    if spec.max_tokens % spec.chunk_tokens:
        raise ModelError(f"{source}: max_tokens must be a multiple of chunk_tokens")
    return spec


def _check_keys(
    values: dict[str, object], of: type[ModelSpec | Thresholds], source: str
) -> None:
    keys = {f.name for f in fields(of)}
    if missing := keys - values.keys():
        raise ModelError(f"{source}: missing {', '.join(sorted(missing))}")
    if unknown := values.keys() - keys:
        raise ModelError(f"{source}: unknown {', '.join(sorted(unknown))}")


def _thresholds(values: object, source: str) -> Thresholds:
    if not isinstance(values, dict):
        raise ModelError(f"{source}: must be a table")
    _check_keys(values, Thresholds, source)
    for key, value in values.items():
        # A whole 0 or 1 is a number too, a boolean isn't; NaN fails the range.
        if (
            not isinstance(value, int | float)
            or isinstance(value, bool)
            or not -1 <= value <= 1
        ):
            raise ModelError(f"{source}: {key} must be a number from -1 to 1")
    return Thresholds(**{key: float(value) for key, value in values.items()})


@cache
def default_spec() -> ModelSpec:
    return read_spec(DEFAULT_MODEL_TOML)


def check_folder(folder: Path, *, measured: bool = True) -> ModelSpec:
    """The parameters of the model in `folder` (`read_spec`), once its files are
    all there."""
    if not folder.is_dir():
        raise ModelError(f"{folder} is not a folder")
    for name in (MODEL_FILE, TOKENIZER_FILE):
        if not (folder / name).is_file():
            raise ModelError(f"{folder} has no {name}")
    return read_spec(folder / MODEL_TOML, measured=measured)
