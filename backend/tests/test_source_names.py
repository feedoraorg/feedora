# SPDX-License-Identifier: AGPL-3.0-only

"""The names of sources in what the AI provider is sent (architecture §11.2)."""

import pytest

from feedora.ai.tasks import articles, digests, scripts
from feedora.ai.tasks.base import source_name

INBOX = "reader@example.com inbox"


@pytest.mark.parametrize(
    ("title", "shown"),
    [
        (INBOX, "Inbox"),
        # What the reader called it, and other sources.
        ("Letters", "Letters"),
        ("reader inbox", "reader inbox"),
        ("Le  Monde\n", "Le Monde"),
        ("Write to me@example.com inbox tips", "Write to me@example.com inbox tips"),
    ],
)
def test_an_inbox_is_named_without_its_address(title, shown):
    assert source_name(title) == shown


def test_no_prompt_holds_a_mailboxs_address():
    story = digests.DigestStory(1, "Issue 3", [INBOX, "Blog"], "today", "Text")
    blocks = [
        articles._story_block(articles.StoryArticle("Issue 3", [INBOX], ""), "Text"),
        digests._story_line(story),
        digests._numbered_block(digests.Numbered(1, story, "Text"), "Text"),
        digests._scope("source", INBOX),
        scripts._spoken_block(scripts.SpokenSection(1, "Issue 3", "Text", INBOX)),
    ]
    for block in blocks:
        assert "Inbox" in block
        assert "reader@example.com" not in block
