"""The window for doing the same thing to many files."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from . import theme
from .batch import DONE, FAILED, KINDS, READY, REFUSED, RUNNING, Batch
from .components import label
from .icons import icon

_LOOKS = {
    READY: ("file-text", "text_secondary"), REFUSED: ("triangle-alert", "warning"),
    RUNNING: ("clock", "accent"), DONE: ("check", "success"), FAILED: ("circle-alert", "error"),
}  # fmt: skip


def tr(text: str) -> str:
    return QCoreApplication.translate("Batch", text)


class BatchDialog(QDialog):
    def __init__(self, parent, batch: Batch, paths: list[Path]):
        super().__init__(parent)
        self.setWindowTitle(tr("Mehrere Dateien bearbeiten"))
        self.resize(820, 600)
        self.setAcceptDrops(True)
        self.batch = batch
        self._folder: Path | None = None

        self.what = QComboBox()
        names = (tr("Verkleinern"), tr("Als PDF/A speichern"), tr("Text erkennen (OCR)"), tr("Drehen"),
                 tr("Bates-Nummern (durchgehend)"), tr("Aufteilen"),
                 tr("Als Bilder speichern"), tr("Als Text speichern"),
                 tr("Als Word speichern"), tr("Nach dem Inhalt benennen"))  # fmt: skip
        for kind, name in zip(KINDS, names, strict=True):
            self.what.addItem(name, kind)
        self.level = self._box((tr("Ohne Verlust"), "exact"), (tr("Gut, zum Drucken"), "good"),
                               (tr("Klein, für E-Mail"), "small"))  # fmt: skip
        self.level.setCurrentIndex(1)
        self.turn = self._box(
            (tr("Nach rechts"), 90), (tr("Nach links"), 270), (tr("Auf den Kopf"), 180)
        )
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText(tr("z. B. MUSTER-"))
        self.prefix.setMaxLength(40)
        self.first = QSpinBox(minimum=1, maximum=999_999_999)
        self.digits = QSpinBox(minimum=1, maximum=12)
        self.digits.setValue(6)
        self.every = QSpinBox(minimum=1, maximum=9999)
        self.every.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.format = self._box(("PNG", "png"), ("JPEG", "jpg"))
        self.dpi = self._box((tr("Bildschirm (96 dpi)"), 96), (tr("Gut (150 dpi)"), 150),
                             (tr("Druck (300 dpi)"), 300))  # fmt: skip
        self.dpi.setCurrentIndex(1)
        self.where = QComboBox()
        self.where.addItem(tr("Neben den Originalen"), "")
        self.where.addItem(tr("Ordner wählen …"), None)
        self.where.activated.connect(self._where)
        self.form = QFormLayout()
        self.form.setHorizontalSpacing(theme.SPACE_L)
        for text, field in (
            (tr("Aufgabe:"), self.what), (tr("Qualität:"), self.level), (tr("Richtung:"), self.turn),
            (tr("Vorsatz:"), self.prefix), (tr("Beginnen mit:"), self.first),
            (tr("Stellen:"), self.digits),
            (tr("Seiten je Datei:"), self.every), (tr("Als:"), self.format),
            (tr("Auflösung:"), self.dpi), (tr("Neue Dateien:"), self.where),
        ):  # fmt: skip
            field.setMinimumHeight(theme.CONTROL_HEIGHT)
            field.setAccessibleName(text.rstrip(":"))
            self.form.addRow(text, field)
        for box in (self.what, self.level, self.turn, self.format, self.dpi):
            box.currentIndexChanged.connect(self._options)
        self.every.valueChanged.connect(self._options)
        self.prefix.textChanged.connect(self._options)
        self.first.valueChanged.connect(self._options)
        self.digits.valueChanged.connect(self._options)

        self.list = QTreeWidget()
        self.list.setHeaderLabels([tr("Datei"), tr("Ergebnis")])
        self.list.setRootIsDecorated(False)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setAccessibleName(tr("Dateien"))
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.list.itemSelectionChanged.connect(self._sync)
        self.add_button = QPushButton(icon("plus"), tr("Dateien …"))
        self.add_button.clicked.connect(self._add)
        self.folder_button = QPushButton(icon("folder-open"), tr("Ganzer Ordner …"))
        self.folder_button.clicked.connect(self._add_folder)
        self.remove_button = QPushButton(tr("Entfernen"))
        self.remove_button.clicked.connect(self._remove)
        row = QHBoxLayout()
        for b in (self.add_button, self.folder_button):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.remove_button)

        self.state = label("", "secondary")
        self.report_button = QPushButton(tr("Bericht speichern …"))
        self.report_button.clicked.connect(self._report)
        self.open_button = QPushButton(tr("Ordner öffnen"))
        self.open_button.clicked.connect(self._open_folder)
        self.go = QPushButton()
        self.go.setProperty("role", "primary")
        self.go.clicked.connect(self._go)
        close = QPushButton(tr("Schliessen"))
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.state, 1)
        for b in (self.report_button, self.open_button, self.go, close):
            bottom.addWidget(b)

        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        hint = label(
            tr("Es entstehen immer neue Dateien. Die Originale bleiben, wie sie sind."), "secondary"
        )
        box.addWidget(hint)
        box.addLayout(self.form)
        box.addLayout(row)
        box.addWidget(self.list, 1)
        box.addLayout(bottom)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        batch.changed.connect(self._fill)
        self.finished.connect(lambda _r: batch.release())
        self._options()
        batch.add(paths)

    @staticmethod
    def _box(*items) -> QComboBox:
        out = QComboBox()
        for text, value in items:
            out.addItem(text, value)
        return out

    # ------------------------------------------------------------ what to do
    def _options(self, *_args) -> None:
        kind = self.what.currentData()
        for field, kinds in (
            (self.level, ("shrink",)), (self.turn, ("rotate",)), (self.every, ("split",)),
            (self.format, ("images",)), (self.dpi, ("images",)), (self.prefix, ("bates",)),
            (self.first, ("bates",)), (self.digits, ("bates",)),
        ):  # fmt: skip
            self.form.setRowVisible(field, kind in kinds)
        self.batch.set_kind(kind, {
            "level": self.level.currentData(), "degrees": self.turn.currentData(),
            "every": self.every.value(), "format": self.format.currentData(),
            "dpi": self.dpi.currentData(), "prefix": " ".join(self.prefix.text().split()),
            "start": self.first.value(), "digits": self.digits.value(),
        })  # fmt: skip

    def _where(self, index: int) -> None:
        if self.where.itemData(index) is not None:
            self._folder = Path(self.where.itemData(index)) if self.where.itemData(index) else None
            return
        name = QFileDialog.getExistingDirectory(self, tr("Ordner für die neuen Dateien"))
        if not name:
            self.where.setCurrentIndex(1 if self._folder else 0)
            return
        self._folder = Path(name)
        if self.where.count() == 3:
            self.where.removeItem(1)
        self.where.insertItem(1, name, name)
        self.where.setCurrentIndex(1)

    # ------------------------------------------------------------ files
    def _add(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, tr("PDFs hinzufügen"), "", tr("PDF-Dateien (*.pdf)")
        )
        self.batch.add([Path(n) for n in names])

    def _add_folder(self) -> None:
        if name := QFileDialog.getExistingDirectory(self, tr("Ordner mit PDFs")):
            self.add_folder(Path(name))

    def add_folder(self, folder: Path) -> None:
        self.batch.add(sorted(p for p in folder.rglob("*.pdf") if p.is_file()))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and not self.batch.running:
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_dir():
                self.add_folder(path)
            else:
                self.batch.add([path])

    def _remove(self) -> None:
        self.batch.remove([i.data(0, Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()])

    # ------------------------------------------------------------ showing
    def _fill(self) -> None:
        items = self.batch.items
        if [self._item(i) for i in range(self.list.topLevelItemCount())] != items:
            self.list.clear()
            for item in items:
                entry = QTreeWidgetItem([item.path.name, ""])
                entry.setData(0, Qt.ItemDataRole.UserRole, item)
                entry.setToolTip(0, str(item.path))
                self.list.addTopLevelItem(entry)
        for k, item in enumerate(items):
            entry = self.list.topLevelItem(k)
            entry.setText(1, item.text)
            entry.setToolTip(1, "\n".join([item.text, *map(str, item.made)]))
            name, colour = _LOOKS.get(item.state, ("clock", "text_secondary"))
            entry.setIcon(0, icon(name, colour))
            if item.state == RUNNING:
                self.list.scrollToItem(entry)
        self._sync()

    def _item(self, row: int):
        return self.list.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole)

    def _sync(self) -> None:
        batch, states = self.batch, [i.state for i in self.batch.items]
        ready, done, failed = (states.count(s) for s in (READY, DONE, FAILED))
        if batch.running:
            total = ready + done + failed + states.count(RUNNING)
            text = tr("{0} von {1} erledigt").format(done + failed, total)
        elif not states:
            text = tr("Ziehen Sie PDFs oder einen Ordner hierher.")
        else:
            parts = [(ready, tr("{0} bereit")), (done, tr("{0} fertig")),
                     (failed, tr("{0} fehlgeschlagen")),
                     (states.count(REFUSED), tr("{0} nicht möglich"))]  # fmt: skip
            text = ", ".join(t.format(n) for n, t in parts if n)
        self.state.setText(text)
        self.go.setText(tr("Anhalten") if batch.running else tr("Starten"))
        self.go.setEnabled(batch.running or (bool(ready) and not batch._working))
        self.report_button.setVisible(not batch.running and bool(done + failed))
        self.open_button.setVisible(not batch.running and bool(done))
        for w in (self.what, self.level, self.turn, self.every, self.format, self.dpi, self.where,
                  self.add_button, self.folder_button):  # fmt: skip
            w.setEnabled(not batch.running)
        self.remove_button.setEnabled(not batch.running and bool(self.list.selectedItems()))

    # ------------------------------------------------------------ doing
    def _go(self) -> None:
        if self.batch.running:
            self.batch.stop()
        else:
            self.batch.start(self._folder)

    def reject(self) -> None:
        if self.batch.running:
            answer = QMessageBox.question(
                self, tr("Anhalten?"), tr("Es wird noch gearbeitet. Anhalten und schliessen?")
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.batch.stop()
        super().reject()

    def _report(self) -> None:
        name, _ = QFileDialog.getSaveFileName(
            self, tr("Bericht speichern"), tr("Bericht.txt"), tr("Textdateien (*.txt)")
        )
        if name:
            try:
                Path(name).write_text(self.batch.report(), encoding="utf-8")
            except OSError:
                self.state.setText(tr("Die Datei konnte nicht geschrieben werden."))

    def _open_folder(self) -> None:
        made = next((p for i in reversed(self.batch.items) for p in i.made), None)
        if made:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(made.parent)))
