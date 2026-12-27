# SPDX-License-Identifier: AGPL-3.0-only

"""The AI output language: the one setting every AI task writes in."""

import sqlite3

from feedora.ai.tasks.base import Language
from feedora.core.settings import read_settings

ENGLISH = Language("en", "English")
# The interface catalogs' languages, as the prompts name them: the names the
# AI output language's select gives them (English Intl.DisplayNames).
INTERFACE_LANGUAGES = {
    language.tag: language
    for language in (
        Language("ar", "Arabic"),
        Language("cs", "Czech"),
        Language("de", "German"),
        ENGLISH,
        Language("es", "Spanish"),
        Language("fr", "French"),
        Language("hi", "Hindi"),
        Language("id", "Indonesian"),
        Language("it", "Italian"),
        Language("ja", "Japanese"),
        Language("ko", "Korean"),
        Language("nl", "Dutch"),
        Language("pl", "Polish"),
        Language("pt", "Portuguese"),
        Language("ru", "Russian"),
        Language("sv", "Swedish"),
        Language("tr", "Turkish"),
        Language("vi", "Vietnamese"),
        Language("zh-Hans", "Simplified Chinese"),
        Language("zh-Hant", "Traditional Chinese"),
    )
}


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
