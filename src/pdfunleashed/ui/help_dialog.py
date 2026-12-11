"""All keys at a glance (F1)."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .actions import ActionRegistry
from .components import label

GROUPS = (
    ("Datei", "open new save save_as rename print export close_tab next_tab prev_tab quit"),
    ("Lesen", "find find_next find_prev back forward bookmark read_aloud present fullscreen "
              "sidebar zoom_in zoom_out zoom_100 fit_page fit_width first prev next last theme"),
    ("Werkzeuge", "select hand area edit_tool add_text add_image tick highlight underline strikeout "
                  "note stamp ink rect ellipse line arrow redact fill"),
    ("Ändern", "undo redo copy paste replace delete_object to_front to_back"),
    ("Seiten", "organize rotate_left rotate_right duplicate paste_pages ocr_all"),
)  # fmt: skip
MOUSE = (
    ("Stufenlos zoomen", "Ctrl + Mausrad"),
    ("Seitwärts blättern", "Shift + Mausrad"),
    ("Zurück und vor", "Daumentasten der Maus"),
    ("Verweis ansehen, ohne hinzugehen", "Zeiger auf dem Link ruhen lassen"),
    ("Ganzen Absatz bearbeiten", "Im Werkzeug «Bearbeiten» auf den Text klicken"),
    ("Absatz verschieben", "Im Werkzeug «Bearbeiten» am Rand des Absatzes ziehen"),
    ("Mehrere Absätze neu schreiben", "Im Werkzeug «Bearbeiten» einen Rahmen darum ziehen"),
    ("Datei umbenennen", "Doppelklick auf den Tab"),
)


def tr(text: str) -> str:
    return QCoreApplication.translate("Help", text)


class HelpDialog(QDialog):
    def __init__(self, parent: QWidget, actions: ActionRegistry):
        super().__init__(parent)
        self.setWindowTitle(tr("Tastenkürzel"))
        self.resize(560, 640)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        hint = label(tr("Am schnellsten: Ctrl+K drücken und tippen, was Sie tun möchten."))
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.field = QLineEdit(placeholderText=tr("Tastenkürzel suchen"))
        self.field.setAccessibleName(tr("Tastenkürzel suchen"))
        self.field.setClearButtonEnabled(True)
        self.field.textChanged.connect(self._filter)
        box.addWidget(self.field)
        self.list = QTreeWidget(columnCount=2, headerHidden=True, rootIsDecorated=False)
        self.list.setObjectName("files")
        self.list.setAccessibleName(tr("Tastenkürzel"))
        self.list.setItemsExpandable(False)
        self.list.setIndentation(theme.SPACE_M)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        known = set(actions.names())
        native = QKeySequence.SequenceFormat.NativeText
        for title, names in GROUPS:
            rows = []
            for name in names.split():
                if name in known and (keys := actions[name].shortcuts()):
                    shown = "  ".join(k.toString(native) for k in keys[:2])
                    rows.append((actions[name].text().removesuffix(" …"), shown))
            self._group(tr(title), rows)
        self._group(tr("Maus"), [(tr(a), tr(b)) for a, b in MOUSE])
        box.addWidget(self.list, 1)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Schliessen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _group(self, title: str, rows: list[tuple[str, str]]) -> None:
        if not rows:
            return
        top = QTreeWidgetItem(self.list, [title])
        font = top.font(0)
        font.setBold(True)
        top.setFont(0, font)
        top.setFirstColumnSpanned(True)
        top.setFlags(Qt.ItemFlag.ItemIsEnabled)
        for row in rows:
            item = QTreeWidgetItem(top, list(row))
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.setExpanded(True)

    def _filter(self, text: str) -> None:
        wanted = text.casefold().strip()
        for i in range(self.list.topLevelItemCount()):
            top = self.list.topLevelItem(i)
            for j in range(top.childCount()):
                row = top.child(j)
                row.setHidden(wanted not in f"{row.text(0)} {row.text(1)}".casefold())
            top.setHidden(all(top.child(j).isHidden() for j in range(top.childCount())))
