"""The Qt parts of starting the program; ``pdfunleashed.app`` itself must stay free of Qt."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, QTranslator, Signal


class Translator(QTranslator):
    """The program's own texts from a catalogue, Qt's from its translation files.

    Keys are called what is printed on Swiss keyboards: «Ctrl», not «Strg».
    """

    def __init__(self, parent=None, texts: dict[tuple[str, str], str] | None = None,
                 record: Path | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self._texts = texts or {}
        self._record = record
        self._seen: set[tuple[str, str]] = set()

    def isEmpty(self) -> bool:  # Qt's name
        return False  # the catalogue counts too

    def translate(self, context, text, disambiguation=None, n=-1):
        if context == "QShortcut" and text in ("Ctrl", "Shift"):
            return text
        if self._record is not None and text and (context, text) not in self._seen:
            self._seen.add((context, text))
            with self._record.open("a", encoding="utf-8") as f:
                print(json.dumps([context, text], ensure_ascii=False), file=f)
        if found := self._texts.get((context, text)):
            return found
        # An empty text would count as a translation.
        return super().translate(context, text, disambiguation, n) or None


class Bell(QObject):
    rung = Signal(list)  # files another start of the program was asked to open
