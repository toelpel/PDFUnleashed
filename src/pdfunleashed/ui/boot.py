"""The Qt parts of starting the program; ``pdfunleashed.app`` itself must stay free of Qt."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTranslator, Signal


class Translator(QTranslator):
    """Keys are called what is printed on Swiss keyboards: «Ctrl», not «Strg»."""

    def translate(self, context, text, disambiguation=None, n=-1):
        if context == "QShortcut" and text in ("Ctrl", "Shift"):
            return text
        # An empty text would count as a translation.
        return super().translate(context, text, disambiguation, n) or None


class Bell(QObject):
    rung = Signal(list)  # files another start of the program was asked to open
