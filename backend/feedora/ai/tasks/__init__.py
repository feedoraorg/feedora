# SPDX-License-Identifier: AGPL-3.0-only

"""The built-in AI tasks, a module for each feature that uses them: each task's
template, the variables it fills, the room it leaves for its answer, and how
its output is read. `base` has what they share."""

from feedora.ai.tasks.articles import CHAT, DISCUSSION_SUMMARY, SUMMARY, TRANSLATION
from feedora.ai.tasks.base import LlmTask
from feedora.ai.tasks.digests import (
    DIGEST_BRIEFS,
    DIGEST_OPENING,
    DIGEST_SECTIONS,
    DIGEST_THEMES,
)
from feedora.ai.tasks.discovery import FEED_DISCOVERY
from feedora.ai.tasks.scripts import SCRIPT_FRAME, SCRIPT_OVERVIEW, SCRIPT_SECTIONS
from feedora.ai.tasks.topics import TOPIC_SUGGESTIONS

TASKS: tuple[LlmTask, ...] = (
    SUMMARY,
    DISCUSSION_SUMMARY,
    CHAT,
    DIGEST_OPENING,
    DIGEST_SECTIONS,
    DIGEST_BRIEFS,
    DIGEST_THEMES,
    SCRIPT_SECTIONS,
    SCRIPT_FRAME,
    SCRIPT_OVERVIEW,
    TOPIC_SUGGESTIONS,
    FEED_DISCOVERY,
    TRANSLATION,
)
