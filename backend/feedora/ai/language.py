"""The AI output language: the one setting every AI task writes in."""

import sqlite3

from feedora.ai.tasks import Language
from feedora.core.settings import read_settings

ENGLISH = Language("en", "English")
# The interface catalogs' languages, as the prompts name them.
INTERFACE_LANGUAGES = {"en": ENGLISH, "fr": Language("fr", "French")}


def output_language(db: sqlite3.Connection, user_id: int) -> Language:
    """The picked language; until one is picked, the user's interface language
    when it is set explicitly, else English: only the browser resolves
    Automatic, and background work has none."""
    settings = read_settings(db, user_id)
    picked = settings.ai_output_language
    if picked != "interface":
        return Language(picked.tag, picked.name)
    return INTERFACE_LANGUAGES.get(settings.interface_language, ENGLISH)
