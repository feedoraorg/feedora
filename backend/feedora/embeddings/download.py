# SPDX-License-Identifier: AGPL-3.0-only

"""The built-in model's files, downloaded on first use.

They come from a pinned revision of the onnx-community ONNX export, into a
folder of `<data>/models/` named after it. Each file is written to a temporary
name and renamed only once its SHA-256 matches the pinned one, so a file under
its final name is whole and trusted. A failed download leaves nothing behind;
the embed loop that asked for it shows the error and tries again later.

A folder set in FEEDORA_EMBEDDING_MODEL is used as is: nothing is downloaded.
"""

import hashlib
import logging
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from feedora.core.config import Config
from feedora.core.http import Fetcher, FetchError
from feedora.embeddings.model import MODEL_FILE, TOKENIZER_FILE

log = logging.getLogger(__name__)

REPOSITORY = "onnx-community/granite-embedding-97m-multilingual-r2-ONNX"
REVISION = "536a9f241cb3f02a9c5995a1e708c784bd274859"
# A new revision downloads into a new folder.
FOLDER = f"granite-embedding-97m-multilingual-r2-{REVISION[:7]}"
PARTIAL = ".part"
READ_SIZE = 1024 * 1024


@dataclass(frozen=True)
class RemoteFile:
    path: str
    """Its path in the repository."""
    name: str
    """Its name in the model folder."""
    size: int
    sha256: str


FILES = (
    RemoteFile(
        "tokenizer.json",
        TOKENIZER_FILE,
        25_301_671,
        "51947676cae1f991fa51c6b9a24e14ee5460e5f0b9f692f13bb3159829d1592a",
    ),
    RemoteFile(
        "onnx/model_quantized.onnx",
        MODEL_FILE,
        97_858_099,
        "704c1ebca5fbb7cd83ced41827658ac4c9990c64f7f2874d22b78044e5022e22",
    ),
)


class HashMismatch(FetchError):
    """The downloaded file isn't the pinned one."""


def url(file: RemoteFile) -> str:
    return f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{file.path}"


def license_notice() -> str:
    """The built-in model's license notice, for the System page."""
    return files(__package__).joinpath("default-model-notice.txt").read_text()


def built_in_folder(config: Config) -> Path:
    return config.data_dir / "models" / FOLDER


async def model_folder(config: Config, fetcher: Fetcher) -> Path:
    """The folder of the model to load: FEEDORA_EMBEDDING_MODEL's, or the
    built-in one's, downloaded first if it isn't whole yet. The built-in folder
    has no feedora-model.toml: its parameters are `default_spec()`. Raises
    FetchError, or OSError for the disk, when a download fails."""
    if config.embedding_model is not None:
        return config.embedding_model
    folder = built_in_folder(config)
    for file in FILES:
        path = folder / file.name
        # A file of another size is not the pinned one (a disk that failed).
        if not path.is_file() or path.stat().st_size != file.size:
            folder.mkdir(parents=True, exist_ok=True)
            await _download(fetcher, file, folder)
    return folder


def unpinned(folder: Path) -> list[RemoteFile]:
    """The built-in files in the folder that aren't the pinned ones: missing,
    or damaged on disk with their size kept (hashed in full: off the event
    loop)."""
    found = []
    for file in FILES:
        path = folder / file.name
        digest = hashlib.sha256()
        try:
            with path.open("rb") as f:
                while chunk := f.read(READ_SIZE):
                    digest.update(chunk)
        except OSError:
            found.append(file)
            continue
        if digest.hexdigest() != file.sha256:
            found.append(file)
    return found


async def _download(fetcher: Fetcher, file: RemoteFile, folder: Path) -> None:
    partial = folder / f"{file.name}{PARTIAL}"
    log.info(
        "Downloading the embedding model",
        extra={"fields": {"file": file.path, "bytes": file.size}},
    )
    try:
        digest = await fetcher.download(url(file), partial, file.size)
        if digest != file.sha256:
            raise HashMismatch(f"{file.path}: SHA-256 {digest}, {file.sha256} pinned")
        partial.rename(folder / file.name)
    finally:
        partial.unlink(missing_ok=True)
