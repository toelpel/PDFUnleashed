"""The Qt parts of starting the program; ``pdfunleashed.app`` itself must stay free of Qt."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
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
    """Files another start of the program was asked to open.

    The doorbell answers before the window exists, so that a second start does not open a window
    of its own. Files that ring before there is a window wait here instead of being lost.
    """

    rung = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._waiting: list[list] | None = []

    def ring(self, files: list) -> None:
        """From any thread."""
        with self._lock:
            if self._waiting is not None:
                self._waiting.append(files)
                return
        self.rung.emit(files)

    def answer(self, receive: Callable[[list], None]) -> None:
        """From the thread of the window, once it can open files."""
        self.rung.connect(receive)
        with self._lock:
            waiting, self._waiting = self._waiting or [], None
        for files in waiting:
            receive(files)
