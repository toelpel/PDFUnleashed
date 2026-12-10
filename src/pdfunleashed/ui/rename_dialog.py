"""Renaming the open file, with names taken from what stands in it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QLineEdit, QPushButton, QVBoxLayout

from . import theme
from .components import label
from .dialogs import _Form
from .icons import icon
from .page_dialogs import safe_name

if TYPE_CHECKING:
    from .document_view import DocumentView


def tr(text: str) -> str:
    return QCoreApplication.translate("Rename", text)


class RenameDialog(_Form):
    def __init__(self, view: DocumentView, names: list[str]):
        super().__init__(view.window(), tr("Umbenennen"), tr("Umbenennen"))
        self._old = view.path
        self.setMinimumWidth(520)
        self.entry = self.row(tr("Name:"), QLineEdit(view.path.stem))
        self.entry.selectAll()
        self.entry.textChanged.connect(self._sync)
        self.choices: list[QPushButton] = []
        names = list(dict.fromkeys(safe_name(n) for n in names if safe_name(n) != view.path.stem))
        if names:
            self.form.addRow(label(tr("Vorschläge aus dem Inhalt"), "secondary"))
            box = QVBoxLayout()
            box.setSpacing(theme.SPACE_S)
            for name in names:
                button = QPushButton(icon("wand-sparkles", "accent"), name.replace("&", "&&"))
                button.setObjectName("suggestion")
                button.clicked.connect(lambda _on, name=name: self._take(name))
                box.addWidget(button)
                self.choices.append(button)
            self.form.addRow(box)
        self._sync()

    @property
    def name(self) -> str:
        text = self.entry.text().strip()
        if text.lower().endswith(".pdf"):
            text = text[:-4]
        return f"{safe_name(text)}.pdf"

    def _take(self, name: str) -> None:
        self.entry.setText(name)
        self.entry.setFocus()

    def _sync(self, *_args) -> None:
        empty = not self.entry.text().strip(" .")
        target = self._old.with_name(self.name)
        taken = not empty and target.exists() and target.name.lower() != self._old.name.lower()
        self.error.hide()
        if taken:
            self.show_error(tr("«{0}» gibt es in diesem Ordner schon.").format(target.name))
        self.ok.setEnabled(not empty and not taken and target.name != self._old.name)
