"""All keys at a glance (F1), and your own keys for any command."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLineEdit,
    QMessageBox,
    QPushButton,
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
    ("Ändern", "undo redo copy paste replace delete_object object_panel to_front to_back"),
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


# Keys the program needs for itself: in fields, lists and dialogs.
RESERVED = {QKeySequence(k) for k in ("Esc", "Tab", "Shift+Tab", "Return", "Enter", "Space",
                                      "Backspace", "Up", "Down", "Left", "Right")}  # fmt: skip
NAME = Qt.ItemDataRole.UserRole


def tr(text: str) -> str:
    return QCoreApplication.translate("Help", text)


def shown(keys: list[QKeySequence]) -> str:
    return "  ".join(k.toString(QKeySequence.SequenceFormat.NativeText) for k in keys[:2])


class HelpDialog(QDialog):
    """``changed`` is called after the user gave a command other keys."""

    def __init__(self, parent: QWidget, actions: ActionRegistry,
                 changed: Callable[[], None] | None = None):  # fmt: skip
        super().__init__(parent)
        self.actions = actions
        self.changed = changed
        self.setWindowTitle(tr("Tastenkürzel"))
        self.resize(600, 680)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        text = tr("Am schnellsten: Ctrl+K drücken und tippen, was Sie tun möchten.")
        if changed is not None:
            text += " " + tr("Ein Doppelklick auf einen Befehl gibt ihm ein eigenes Tastenkürzel.")
        hint = label(text)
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
        known, placed = set(actions.names()), set()
        for title, names in GROUPS:
            rows = [n for n in names.split() if n in known]
            placed.update(rows)
            self._group(tr(title), [self._row(n) for n in rows])
        others = sorted((n for n in actions.names() if n not in placed),
                        key=lambda n: actions[n].text().casefold())  # fmt: skip
        self._group(tr("Weitere Befehle"), [self._row(n) for n in others])
        self._group(tr("Maus"), [(tr(a), tr(b)) for a, b in MOUSE])
        self.list.itemDoubleClicked.connect(lambda item, _col: self.edit(item))
        self.list.currentItemChanged.connect(lambda *_: self._enable())
        box.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.change = QPushButton(tr("Tastenkürzel ändern …"))
        self.change.clicked.connect(lambda: self.edit(self.list.currentItem()))
        self.reset_all = QPushButton(tr("Alle zurücksetzen"))
        self.reset_all.clicked.connect(self._reset_all)
        row.addWidget(self.change)
        row.addWidget(self.reset_all)
        row.addStretch(1)
        buttons = QDialogButtonBox()
        buttons.addButton(tr("Schliessen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        box.addLayout(row)
        self.change.setVisible(changed is not None)
        self.reset_all.setVisible(changed is not None)
        self._enable()

    def _row(self, name: str) -> tuple[str, str, str]:
        action = self.actions[name]
        return action.text().removesuffix("…").rstrip(), shown(action.shortcuts()), name

    def _enable(self) -> None:
        item = self.list.currentItem()
        self.change.setEnabled(bool(item and item.data(0, NAME)))
        self.reset_all.setEnabled(bool(self.actions.own()))

    def _refresh(self) -> None:
        for i in range(self.list.topLevelItemCount()):
            top = self.list.topLevelItem(i)
            for j in range(top.childCount()):
                if name := top.child(j).data(0, NAME):
                    top.child(j).setText(1, shown(self.actions[name].shortcuts()))
        self._enable()

    def edit(self, item: QTreeWidgetItem | None) -> None:
        name = item.data(0, NAME) if item else None
        if not name or self.changed is None:
            return
        dialog = KeyDialog(self, self.actions, name)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.set_keys(name, dialog.keys)

    def set_keys(self, name: str, keys: list[QKeySequence]) -> bool:
        """Give a command these keys; a key another command has is moved after asking."""
        for key in keys:
            other = self.actions.owner(key, but=name)
            if other is None:
                continue
            title = self.actions[other].text().removesuffix("…").rstrip()
            asked = QMessageBox.question(
                self, tr("Tastenkürzel schon vergeben"),
                tr("«{0}» gehört schon zu «{1}». Dort entfernen und hier verwenden?").format(
                    key.toString(QKeySequence.SequenceFormat.NativeText), title),
            )  # fmt: skip
            if asked != QMessageBox.StandardButton.Yes:
                return False
            self.actions.set_keys(other, [k for k in self.actions[other].shortcuts() if k != key])
        self.actions.set_keys(name, keys)
        self._refresh()
        if self.changed:
            self.changed()
        return True

    def _reset_all(self) -> None:
        for name in list(self.actions.own()):
            self.actions.set_keys(name, self.actions.default_keys(name))
        self._refresh()
        if self.changed:
            self.changed()

    def _group(self, title: str, rows: list[tuple]) -> None:
        if not rows:
            return
        top = QTreeWidgetItem(self.list, [title])
        font = top.font(0)
        font.setBold(True)
        top.setFont(0, font)
        top.setFirstColumnSpanned(True)
        top.setFlags(Qt.ItemFlag.ItemIsEnabled)
        for row in rows:
            item = QTreeWidgetItem(top, list(row[:2]))
            if len(row) > 2:
                item.setData(0, NAME, row[2])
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


class KeyDialog(QDialog):
    """A new key for one command. ``keys`` is the result: none, one, or the defaults."""

    def __init__(self, parent: QWidget, actions: ActionRegistry, name: str):
        super().__init__(parent)
        self.setWindowTitle(tr("Tastenkürzel ändern"))
        self.name, self.actions = name, actions
        self.keys: list[QKeySequence] = list(actions[name].shortcuts())
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        title = actions[name].text().removesuffix("…").rstrip()
        hint = label(tr("Drücken Sie die neuen Tasten für «{0}».").format(title))
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.field = QKeySequenceEdit()
        self.field.setMaximumSequenceLength(1)
        self.field.setClearButtonEnabled(True)
        self.field.setAccessibleName(tr("Neues Tastenkürzel"))
        if self.keys:
            self.field.setKeySequence(self.keys[0])
        box.addWidget(self.field)
        self.error = label("", "secondary")
        self.error.setWordWrap(True)
        box.addWidget(self.error)
        buttons = QDialogButtonBox()
        defaults = buttons.addButton(tr("Standard"), QDialogButtonBox.ButtonRole.ResetRole)
        defaults.clicked.connect(self._defaults)
        buttons.addButton(tr("Übernehmen"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(tr("Abbrechen"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.field.setFocus()

    def _defaults(self) -> None:
        self.keys = self.actions.default_keys(self.name)
        super().accept()

    def accept(self) -> None:
        key = self.field.keySequence()
        if key in RESERVED:
            self.error.setText(
                tr("Diese Taste braucht das Programm selbst. Bitte eine andere wählen.")
            )
            return
        self.keys = [] if key.isEmpty() else [key]
        super().accept()
