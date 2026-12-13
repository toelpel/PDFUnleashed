"""Searching many PDFs at once: the open documents, or every PDF in a folder."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .components import label, plain, primary_button

MAX_FILES = 5000
MAX_HITS = 50  # per file, as the worker's MAX_FILE_HITS
PAGE, PATH = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


def pdfs_in(folder: Path, deep: bool, limit: int = MAX_FILES) -> list[Path]:
    """The PDFs of a folder, sorted, at most ``limit``."""
    found: list[Path] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if deep else []
        for name in sorted(files, key=str.lower):
            if name.lower().endswith(".pdf"):
                found.append(Path(root) / name)
                if len(found) >= limit:
                    return found
    return found


class FileSearchDialog(QDialog):
    """``open_hit`` is emitted with the file (or open document), its page and the query."""

    open_hit = Signal(object, int, str)  # path or session, page, query

    def __init__(
        self, parent: QWidget, worker: WorkerClient, documents: Callable[[], list[tuple]],
        folder: Path,
    ):  # fmt: skip
        super().__init__(parent)
        self.setWindowTitle(self.tr("In Dateien suchen"))
        self.resize(760, 560)
        self._worker, self._documents, self._folder = worker, documents, folder
        self._todo: list[tuple[str, object, str]] = []  # kind, path or session, name
        self._from, self._file_hits, self._file_chars = 0, [], 0  # the file being searched
        self._query, self._done, self._hits = "", 0, 0
        self._files_with_hits = 0
        self._skipped = {"no_text": 0, "locked": 0, "unreadable": 0}
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        row = QHBoxLayout()
        self.field = QLineEdit(placeholderText=self.tr("Suchbegriff"))
        self.field.setAccessibleName(self.tr("Suchbegriff"))
        self.field.setClearButtonEnabled(True)
        self.field.returnPressed.connect(self.start)
        self.go = primary_button(self.tr("Suchen"), "search")
        self.go.clicked.connect(self.start)
        self.stop = QPushButton(self.tr("Anhalten"))
        self.stop.clicked.connect(self.halt)
        self.stop.hide()
        row.addWidget(self.field, 1)
        row.addWidget(self.go)
        row.addWidget(self.stop)
        box.addLayout(row)
        where = QHBoxLayout()
        where.addWidget(QLabel(self.tr("In:")))
        self.place = QComboBox()
        self.place.setAccessibleName(self.tr("Wo suchen"))
        self.place.addItem(self.tr("Allen offenen Dokumenten"), "open")
        self.place.addItem(str(folder), "folder")
        self.place.addItem(self.tr("Anderem Ordner …"), "choose")
        self.place.setCurrentIndex(0 if documents() else 1)
        self.place.activated.connect(self._place_chosen)
        self.deep = QCheckBox(self.tr("Mit Unterordnern"))
        self.deep.setChecked(True)
        self.case = QCheckBox(self.tr("Gross-/Kleinschreibung"))
        self.words = QCheckBox(self.tr("Ganze Wörter"))
        where.addWidget(self.place, 1)
        for widget in (self.deep, self.case, self.words):
            where.addWidget(widget)
        box.addLayout(where)
        self.results = QTreeWidget()
        self.results.setHeaderHidden(True)
        self.results.setAccessibleName(self.tr("Treffer"))
        self.results.setUniformRowHeights(True)
        self.results.itemActivated.connect(self._activated)
        box.addWidget(self.results, 1)
        self.status = label("", "secondary")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        hint = label(self.tr("Doppelklick öffnet die Fundstelle. Gescannte PDFs ohne erkannten "
                             "Text lassen sich nicht durchsuchen."), "secondary")  # fmt: skip
        hint.setWordWrap(True)
        box.addWidget(hint)
        self._sync_place()

    # ------------------------------------------------------------ where
    def _place_chosen(self, _index: int) -> None:
        if self.place.currentData() == "choose":
            chosen = QFileDialog.getExistingDirectory(self, self.tr("Ordner wählen"),
                                                      str(self._folder))  # fmt: skip
            if chosen:
                self._folder = Path(chosen)
                self.place.setItemText(1, str(self._folder))
            self.place.setCurrentIndex(1)
        self._sync_place()

    def _sync_place(self) -> None:
        self.deep.setEnabled(self.place.currentData() == "folder")

    def set_folder(self, folder: Path) -> None:
        self._folder = folder
        self.place.setItemText(1, str(folder))
        self.place.setCurrentIndex(1)
        self._sync_place()

    # ------------------------------------------------------------ searching
    @property
    def _group(self) -> str:
        return f"filesearch:{id(self)}"

    def start(self) -> None:
        self.halt()
        query = self.field.text().strip()
        if not query:
            return
        self.results.clear()
        self._query, self._done, self._hits, self._files_with_hits = query, 0, 0, 0
        self._from, self._file_hits, self._file_chars = 0, [], 0
        self._skipped = dict.fromkeys(self._skipped, 0)
        if self.place.currentData() == "open":
            self._todo = [("session", s, name) for s, name in self._documents()]
        else:
            files = pdfs_in(self._folder, self.deep.isChecked())
            self._todo = [("path", p, p.name) for p in files]
        self._total = len(self._todo)
        if not self._todo:
            self.status.setText(self.tr("Hier gibt es keine PDF-Dateien."))
            return
        self.go.hide()
        self.stop.show()
        self._next()

    def halt(self) -> None:
        self._worker.cancel(self._group)
        self._todo = []
        self.stop.hide()
        self.go.show()

    def _next(self) -> None:
        if not self._todo:
            self.halt()
            self._report(done=True)
            return
        kind, where, name = self._todo[0]
        args = {"query": self._query, "case": self.case.isChecked(),
                "words": self.words.isChecked(), kind: str(where),
                "start": self._from, "room": MAX_HITS - len(self._file_hits)}  # fmt: skip
        self._worker.request(
            "search_file", args,
            lambda found, _p: self._part(where, name, found),
            lambda _code, _message: self._part(where, name, {"hits": [], "unreadable": True}),
            priority=8, group=self._group,
        )  # fmt: skip

    def _part(self, where, name: str, found: dict) -> None:
        """A thick file comes in parts; the file is done after its last one."""
        if not self._todo:  # stopped meanwhile
            return
        self._file_hits += found["hits"]
        self._file_chars += found.get("chars", 0)
        if found.get("next") is not None and self._todo:
            self._from = found["next"]
            self._next()
            return
        if not (found.get("locked") or found.get("unreadable")):
            found = {**found, "no_text": self._file_chars == 0}
        found = {**found, "hits": self._file_hits}
        self._todo.pop(0)
        self._from, self._file_hits, self._file_chars = 0, [], 0
        self._found(where, name, found)

    def _found(self, where, name: str, found: dict) -> None:
        self._done += 1
        for key in self._skipped:
            if found.get(key):
                self._skipped[key] += 1
        hits = found["hits"]
        if hits:
            self._files_with_hits += 1
            self._hits += len(hits)
            more = "+" if found.get("more") else ""
            item = QTreeWidgetItem([f"{name}  ({len(hits)}{more})"])
            item.setToolTip(0, str(where) if isinstance(where, Path) else name)
            item.setData(0, PATH, where)
            item.setData(0, PAGE, hits[0]["page"])
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            for hit in hits:
                text = self.tr("S. {0}: {1}").format(
                    hit["page"] + 1, f"… {hit['before']} «{hit['match']}» {hit['after']} …"
                )
                child = QTreeWidgetItem([text])
                child.setToolTip(0, plain(text))
                child.setData(0, PATH, where)
                child.setData(0, PAGE, hit["page"])
                item.addChild(child)
            self.results.addTopLevelItem(item)
            item.setExpanded(self._files_with_hits <= 5)
        self._report(done=False)
        self._next()

    def _report(self, *, done: bool) -> None:
        parts = [self.tr("{0} Treffer in {1} von {2} Dateien").format(
            self._hits, self._files_with_hits, self._done)]  # fmt: skip
        if not done:
            parts[0] += self.tr(" (noch {0})").format(self._total - self._done)
        for key, text in (("no_text", self.tr("{0} ohne Text (Scan)")),
                          ("locked", self.tr("{0} mit Passwort")),
                          ("unreadable", self.tr("{0} nicht lesbar"))):  # fmt: skip
            if self._skipped[key]:
                parts.append(text.format(self._skipped[key]))
        self.status.setText(" · ".join(parts))

    def _activated(self, item: QTreeWidgetItem, _column: int) -> None:
        self.open_hit.emit(item.data(0, PATH), item.data(0, PAGE), self._query)

    def closeEvent(self, event) -> None:
        self.halt()
        super().closeEvent(event)

    def reject(self) -> None:
        self.halt()
        super().reject()
