# SPDX-License-Identifier: AGPL-3.0-only

"""The largest bodies of the requests (architecture §15). A body is read whole
before its fields are checked, and before the session is."""

# Every request but those below.
MAX_BODY_BYTES = 1_000_000
# The three whose text or list has no small bound: an OPML file (2 million
# characters, of 6 bytes at most in JSON), the ids Mark all as read marked, to
# undo it, and an article translated on the device.
LARGE_BODY_BYTES = 12_100_000
