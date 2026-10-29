import logging

import pytest


@pytest.fixture(autouse=True)
def restore_logging():
    """setup_logging replaces the root logger's handlers: undo it after each test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
