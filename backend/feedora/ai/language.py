"""The AI output language: the one setting every AI task writes in."""

import sqlite3

from feedora.ai.tasks import Language
from feedora.core.settings import read_settings

ENGLISH = Language("en", "English")
# The interface catalogs' languages, as the prompts name them.
INTERFACE_LANGUAGES = {"en": ENGLISH, "fr": Language("fr", "French")}


def output_language(db: sqlite3.Connection, user_id: int) -> Language:
    """The picked language; until one is picked, the user's interface language:
    on Automatic, the one it chose on the device that started last, since only
    a browser resolves it and background work has none; else English."""
    settings = read_settings(db, user_id)
    picked = settings.ai_output_language
    if picked != "interface":
        return Language(picked.tag, picked.name)
    interface = settings.interface_language
    if interface == "auto":
        interface = settings.automatic_language
    return INTERFACE_LANGUAGES.get(interface or "en", ENGLISH)
