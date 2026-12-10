"""Tidying up scans: what was found, what to do about it, and how it will look."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QCheckBox

from pdfunleashed.domain import page_range

from .components import label
from .dialogs import _Form
from .previews import PageView, PreviewPane

if TYPE_CHECKING:
    from .document_view import DocumentView


def tr(text: str) -> str:
    return QCoreApplication.translate("Clean", text)


class CleanDialog(_Form):
    def __init__(self, view: DocumentView, found: list[dict]):
        self._found = found
        pages = view.model.pages
        self._skewed = [n for n, f in enumerate(found) if f["angle"]]
        self._blank = [n for n, f in enumerate(found) if f["blank"]][: len(pages) - 1]
        self._grey = [n for n, f in enumerate(found) if f["grey"]]
        worst = max(self._skewed, key=lambda n: abs(found[n]["angle"]), default=None)
        start = next((n for n in (worst, *self._grey, *self._blank) if n is not None), 0)
        self.picture = PageView(view._worker, view.session, pages, start)
        self.pane = PreviewPane(self.picture, list(range(len(pages))))
        super().__init__(view.window(), tr("Scan aufräumen"), tr("Aufräumen"), self.pane)
        self.resize(860, 600)
        self.straight = self._option(
            tr("Gerade richten"), self._skewed,
            tr("Bis zu {0}° schief").format(f"{abs(found[worst]['angle']):.1f}")
            if worst is not None else tr("Alle Seiten liegen gerade."),
        )  # fmt: skip
        self.blank = self._option(
            tr("Leere Seiten entfernen"), self._blank, tr("Keine leeren Seiten gefunden.")
        )
        self.white = self._option(
            tr("Weisser Hintergrund"), self._grey,
            tr("Bilder werden neu gespeichert, farbige Flächen heller.")
            if self._grey else tr("Der Hintergrund ist schon weiss."),
        )  # fmt: skip
        self.white.setChecked(False)
        self.before = QCheckBox(tr("Vorher zeigen"))
        self.before.toggled.connect(self._sync)
        self.form.addRow(label(""))
        self.form.addRow(self.before)
        self.pane.page_changed.connect(self._sync)
        self.finished.connect(self.picture.release)
        self._ready = True
        self._sync()

    _ready = False

    def _option(self, title: str, pages: list[int], text: str) -> QCheckBox:
        box = QCheckBox(title)
        box.setEnabled(bool(pages))
        box.setChecked(bool(pages))
        box.toggled.connect(self._sync)
        if pages:
            which = tr("Seite") if len(pages) == 1 else tr("Seiten")
            shown = f"{which} {page_range.describe(pages)}"
            text = shown if pages is self._blank else f"{shown}: {text}"
        note = label(text, "secondary")
        note.setWordWrap(True)
        note.setFixedWidth(250)
        note.setContentsMargins(26, 0, 0, 8)
        self.form.addRow(box)
        self.form.addRow(note)
        return box

    def values(self) -> tuple[list[list], list[int]]:
        """What to do per page, and the pages to remove."""
        drop = self._blank if self.blank.isChecked() else []
        out = []
        for n, f in enumerate(self._found):
            angle = f["angle"] if self.straight.isChecked() else 0.0
            white = f["grey"] and self.white.isChecked()
            if (angle or white) and n not in drop:
                out.append([n, angle, white])
        return out, list(drop)

    def _sync(self, *_args) -> None:
        if not self._ready:
            return
        pages, drop = self.values()
        self.ok.setEnabled(bool(pages or drop))
        here = next((p for p in pages if p[0] == self.picture.page), None)
        if here and not self.before.isChecked():
            self.picture.set_change("clean", {"angle": here[1], "white": here[2]})
        else:
            self.picture.set_change(None)
