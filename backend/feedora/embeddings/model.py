"""Which embedding model runs, and its parameters.

The built-in model's parameters are in `default-model.toml`. FEEDORA_EMBEDDING_MODEL
can point to a folder of another model instead: `model.onnx`, `tokenizer.json` and
a `feedora-model.toml` with the same keys.
"""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Literal, get_args

DEFAULT_MODEL_TOML = Path(__file__).parent / "default-model.toml"
MODEL_FILE = "model.onnx"
TOKENIZER_FILE = "tokenizer.json"
MODEL_TOML = "feedora-model.toml"

type Pooling = Literal["cls", "mean"]


class ModelError(Exception):
    """A model folder or its parameters can't be used."""


@dataclass(frozen=True)
class ModelSpec:
    name: str
    dimension: int
    pooling: Pooling
    normalize: bool
    max_tokens: int
    chunk_tokens: int
    prefix: str


def read_spec(path: Path) -> ModelSpec:
    try:
        with path.open("rb") as f:
            values = tomllib.load(f)
    except OSError as e:
        raise ModelError(f"{path}: can't be read: {e.strerror}") from e
    except tomllib.TOMLDecodeError as e:
        raise ModelError(f"{path}: not valid TOML: {e}") from e
    return parse_spec(values, path.name)


def parse_spec(values: dict[str, object], source: str) -> ModelSpec:
    keys = {f.name for f in fields(ModelSpec)}
    if missing := keys - values.keys():
        raise ModelError(f"{source}: missing {', '.join(sorted(missing))}")
    if unknown := values.keys() - keys:
        raise ModelError(f"{source}: unknown {', '.join(sorted(unknown))}")
    for key in ("name", "prefix"):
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
    spec = ModelSpec(**values)  # ty: ignore[invalid-argument-type]
    if spec.max_tokens % spec.chunk_tokens:
        raise ModelError(f"{source}: max_tokens must be a multiple of chunk_tokens")
    return spec


def default_spec() -> ModelSpec:
    return read_spec(DEFAULT_MODEL_TOML)


def check_folder(folder: Path) -> ModelSpec:
    """The parameters of the model in `folder`, once its files are all there."""
    if not folder.is_dir():
        raise ModelError(f"{folder} is not a folder")
    for name in (MODEL_FILE, TOKENIZER_FILE):
        if not (folder / name).is_file():
            raise ModelError(f"{folder} has no {name}")
    return read_spec(folder / MODEL_TOML)
