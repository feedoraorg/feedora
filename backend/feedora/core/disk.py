# SPDX-License-Identifier: AGPL-3.0-only

"""The room on the disk of the data folder, and the errors a full one gives."""

import errno
import shutil
import sqlite3
from pathlib import Path

# Less free than this is a notice: room to fetch for weeks still, and to act.
LOW_BYTES = 500_000_000


def free_bytes(data_dir: Path) -> int | None:
    """What Feedora may still write; None on a file system that doesn't say."""
    usage = shutil.disk_usage(data_dir)
    return usage.free if usage.total else None


def low_free_bytes(data_dir: Path) -> int | None:
    """What is free, when it is little."""
    free = free_bytes(data_dir)
    return free if free is not None and free < LOW_BYTES else None


def is_disk_full(error: BaseException) -> bool:
    """Whether a write failed for lack of room, on the disk or in a quota."""
    if isinstance(error, sqlite3.Error):
        return getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
    return isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT)
