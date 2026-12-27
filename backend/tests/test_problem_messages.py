# SPDX-License-Identifier: AGPL-3.0-only

"""Every problem code the server sends has a message in the interface's
English catalog, so no English `detail` shows in another language."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT.parent / "frontend" / "src" / "locales" / "en.json"

# A code as the server writes one: Problem(status, "code", …),
# ProviderError("code", …), a stream event's {"code": "code"} or code="code".
CODES = re.compile(
    r"""Problem\(\s*\d+\s*,\s*"(\w+)"|ProviderError\(\s*"(\w+)"|"code":\s*"([a-z_]+)"|\bcode="([a-z_]+)\""""
)
# HTTP errors take their status's name as the code (problems.py).
STATUS_CODES = {"not_found", "method_not_allowed", "content_too_large"}


def _sent_codes() -> set[str]:
    codes = set(STATUS_CODES)
    for path in (ROOT / "feedora").rglob("*.py"):
        for match in CODES.finditer(path.read_text()):
            codes.add(next(group for group in match.groups() if group))
    return codes


def test_the_scan_finds_the_codes():
    codes = _sent_codes()
    assert {"source_exists", "ai_bad_response", "internal_error"} <= codes
    assert len(codes) > 60


def test_every_code_the_server_sends_has_a_message():
    messages = json.loads(CATALOG.read_text())
    missing = sorted(code for code in _sent_codes() if f"error.{code}" not in messages)
    assert missing == []
