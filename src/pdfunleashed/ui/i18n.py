"""Which language the program speaks, and its translations (German is the original).

The catalogues are ``resources/i18n/<code>.json``: ``{context: {German: translation}}``. A text
without a translation stays German. ``scripts/i18n.py`` finds new texts and checks the catalogues.
"""

from __future__ import annotations

import json
import os
from importlib import resources
from pathlib import Path

from PySide6.QtCore import QLocale

LANGUAGES = {"de": "Deutsch", "fr": "Français", "it": "Italiano", "en": "English"}
RECORD = "PDFUNLEASHED_I18N_RECORD"  # for scripts/i18n.py: write down every text asked for


def choose(setting: str) -> str:
    """The language set by the user, otherwise the one of Windows if there is one, else German."""
    if setting in LANGUAGES:
        return setting
    for name in QLocale.system().uiLanguages():
        code = name[:2].lower()
        if code in LANGUAGES:
            return code
    return "de"


def catalogue(code: str) -> dict[tuple[str, str], str]:
    if code == "de":
        return {}
    path = resources.files("pdfunleashed") / "resources" / "i18n" / f"{code}.json"
    try:
        found = json.loads(path.read_text("utf-8"))
    except OSError, ValueError:
        return {}
    return {(context, source): text for context, texts in found.items()
            for source, text in texts.items() if text}  # fmt: skip


def recording() -> Path | None:
    place = os.environ.get(RECORD)
    return Path(place) if place else None
