"""Left of the page: thumbnails, bookmarks and comments."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import IconButton, label, plain
from .icons import icon
from .pages import PageList

_DATA = Qt.ItemDataRole.UserRole
PAGES, BOOKMARKS, COMMENTS, ATTACHMENTS, ASSISTANT = range(5)
NAMED = 240  # pixels; narrower, the tabs show pictures only


def _hint(text: str) -> QWidget:
    w = label(text, "secondary")
    w.setWordWrap(True)
    w.setAlignment(Qt.AlignmentFlag.AlignTop)
    w.setContentsMargins(*[theme.SPACE_M] * 4)
    return w


class OutlineTree(QTreeWidget):
    target = Signal(int, float)
    edited = Signal(list)  # the new entries

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setAccessibleName(self.tr("Lesezeichen"))
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemClicked.connect(self._go)
        self.itemActivated.connect(self._go)
        self.itemChanged.connect(self._renamed)
        self.editable = False

    def set_entries(self, entries: list[dict]) -> None:
        self.blockSignals(True)
        self.clear()
        parents: list[tuple[int, QTreeWidgetItem]] = []
        for n, e in enumerate(entries):
            while parents and parents[-1][0] >= e["level"]:
                parents.pop()
            item = QTreeWidgetItem(parents[-1][1] if parents else self, [e["title"]])
            item.setToolTip(0, plain(e["title"]))
            item.setData(0, _DATA, (e["page"], e["y"], n))
            if e["page"] >= 0:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setDisabled(e["page"] < 0)
            parents.append((e["level"], item))
        self.expandToDepth(0)
        self.blockSignals(False)

    def entries(self) -> list[dict]:
        out: list[dict] = []

        def walk(item: QTreeWidgetItem, level: int) -> None:
            page, y, n = item.data(0, _DATA)
            out.append({"level": level, "title": item.text(0), "page": page, "y": y, "n": n})
            for i in range(item.childCount()):
                walk(item.child(i), level + 1)

        for i in range(self.topLevelItemCount()):
            walk(self.topLevelItem(i), 1)
        return out

    def _go(self, item: QTreeWidgetItem) -> None:
        page, y, _ = item.data(0, _DATA)
        if page >= 0:
            self.target.emit(page, y)

    def _renamed(self, item: QTreeWidgetItem) -> None:
        if item.text(0).strip():
            self.edited.emit(self.entries())

    def add(self, title: str, page: int, y: float) -> None:
        """At its place in the document; below the same heading as its neighbours."""
        entries = self.entries()
        here = [i for i, e in enumerate(entries) if (e["page"], e["y"]) <= (page, y)]
        at = here[-1] + 1 if here else 0
        level = entries[at - 1]["level"] if at else 1
        entries.insert(at, {"level": level, "title": title, "page": page, "y": y})
        self.edited.emit(entries)

    def remove(self, item: QTreeWidgetItem) -> None:
        """What is below it moves up one step."""
        gone = item.data(0, _DATA)[2]
        out, depth = [], None
        for e in self.entries():
            if e["n"] == gone:
                depth = e["level"]
                continue
            if depth is not None and e["level"] <= depth:
                depth = None
            out.append({**e, "level": e["level"] - (depth is not None)})
        self.edited.emit(out)

    def shift(self, item: QTreeWidgetItem, step: int) -> None:
        n, out, depth = item.data(0, _DATA)[2], [], None
        for e in self.entries():
            if e["n"] == n:
                depth = e["level"]
            elif depth is not None and e["level"] <= depth:
                depth = None
            out.append({**e, "level": e["level"] + (step if depth is not None else 0)})
        self.edited.emit(out)

    def _menu(self, pos) -> None:
        item = self.itemAt(pos)
        if not item or not self.editable:
            return
        menu = QMenu(self)
        menu.addAction(icon("pencil"), self.tr("Umbenennen")).triggered.connect(
            lambda: self.editItem(item)
        )
        deeper = menu.addAction(self.tr("Eine Stufe tiefer"))
        deeper.setEnabled(self.itemAbove(item) is not None)
        deeper.triggered.connect(lambda: self.shift(item, 1))
        up = menu.addAction(self.tr("Eine Stufe höher"))
        up.setEnabled(item.parent() is not None)
        up.triggered.connect(lambda: self.shift(item, -1))
        menu.addSeparator()
        menu.addAction(icon("trash-2"), self.tr("Löschen")).triggered.connect(
            lambda: self.remove(item)
        )
        menu.exec(self.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def keyPressEvent(self, event) -> None:
        item = self.currentItem()
        if event.key() == Qt.Key.Key_Delete and item and self.editable:
            self.remove(item)
        elif event.key() != Qt.Key.Key_F2 or self.editable:
            super().keyPressEvent(event)


class Bookmarks(QWidget):
    add_wanted = Signal()
    headings_wanted = Signal()

    def __init__(self):
        super().__init__()
        self.tree = OutlineTree()
        self._none = _hint(
            self.tr(
                "Dieses Dokument hat keine Lesezeichen. «Automatisch» erstellt sie aus den "
                "Überschriften."
            )
        )
        self._stack = QStackedWidget()
        self._stack.addWidget(self._none)
        self._stack.addWidget(self.tree)
        self.add = QPushButton(icon("plus"), "")
        self.add.setToolTip(self.tr("Lesezeichen für diese Seite (Ctrl+Shift+B)"))
        self.add.setAccessibleName(self.tr("Lesezeichen für diese Seite"))
        self.auto = QPushButton(icon("wand-sparkles"), self.tr("Automatisch"))
        self.auto.setToolTip(self.tr("Lesezeichen aus den Überschriften erstellen"))
        self.add.clicked.connect(self.add_wanted)
        self.auto.clicked.connect(self.headings_wanted)
        row = QHBoxLayout()
        row.setContentsMargins(*[theme.SPACE_S] * 4)
        row.setSpacing(theme.SPACE_XS)
        row.addWidget(self.add)
        row.addWidget(self.auto)
        row.addStretch()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._stack, 1)
        box.addLayout(row)

    def set_entries(self, entries: list[dict]) -> None:
        self.tree.set_entries(entries)
        self._stack.setCurrentIndex(1 if entries else 0)
        self.auto.setVisible(not entries)

    def set_editable(self, on: bool) -> None:
        self.tree.editable = on
        self.add.setEnabled(on)
        self.auto.setEnabled(on)


_KINDS = {
    "Highlight": ("highlighter", "Markiert"), "Underline": ("underline", "Unterstrichen"),
    "Squiggly": ("underline", "Unterstrichen"), "StrikeOut": ("strikethrough", "Durchgestrichen"),
    "Text": ("message-square", "Kommentar"), "FreeText": ("type", "Text"),
    "Stamp": ("stamp", "Stempel"), "Ink": ("pen-line", "Zeichnung"),
    "Redact": ("redact", "Zum Schwärzen"), "FileAttachment": ("file-text", "Anhang"),
}  # fmt: skip


class Comments(QWidget):
    """Every comment and mark of the document."""

    chosen = Signal(dict)
    edit_wanted = Signal(dict)
    delete_wanted = Signal(dict)

    def __init__(self):
        super().__init__()
        self.filter = QLineEdit(clearButtonEnabled=True)
        self.filter.setPlaceholderText(self.tr("Kommentare filtern"))
        self.filter.setAccessibleName(self.tr("Kommentare filtern"))
        self.filter.textChanged.connect(self._fill)
        self.list = QListWidget()
        self.list.setAccessibleName(self.tr("Kommentare"))
        self.list.setWordWrap(True)
        self.list.setIconSize(QSize(theme.ICON_S, theme.ICON_S))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setObjectName("doubts")
        self.list.itemClicked.connect(lambda i: self.chosen.emit(i.data(_DATA)))
        self.list.itemActivated.connect(lambda i: self.edit_wanted.emit(i.data(_DATA)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self._none = _hint(
            self.tr(
                "Noch keine Kommentare. Text auswählen und «Markieren» wählen, oder mit N einen "
                "Kommentar setzen."
            )
        )
        self._stack = QStackedWidget()
        self._stack.addWidget(self._none)
        self._stack.addWidget(self.list)
        self.copy_all = QPushButton(icon("copy"), "  " + self.tr("Alle kopieren"))
        self.copy_all.clicked.connect(self._copy)
        top, bottom = QHBoxLayout(), QHBoxLayout()
        for row in (top, bottom):
            row.setContentsMargins(*[theme.SPACE_S] * 4)
        top.addWidget(self.filter)
        bottom.addWidget(self.copy_all)
        bottom.addStretch()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addLayout(top)
        box.addWidget(self._stack, 1)
        box.addLayout(bottom)
        self.editable = False
        self._all: list[dict] = []
        self.set_entries([])

    def set_entries(self, entries: list[dict]) -> None:
        self._all = entries
        self.filter.setVisible(len(entries) > 5 or bool(self.filter.text()))
        self.copy_all.setVisible(bool(entries))
        self._fill()

    def _kind(self, e: dict) -> str:
        return self.tr(_KINDS.get(e["kind"], ("", "Anmerkung"))[1])

    def _line(self, e: dict) -> str:
        parts = [f"«{e['about']}»"] if e["about"] else []
        if e["text"] and e["text"] != e["about"]:
            parts.append(e["text"])
        return " ".join(parts)

    def _fill(self) -> None:
        wanted = self.filter.text().casefold().strip()
        here = self.list.currentItem().data(_DATA)["xref"] if self.list.currentItem() else None
        self.list.clear()
        for e in self._all:
            text, kind = self._line(e), self._kind(e)
            if wanted and wanted not in f"{text} {kind} {e['author']}".casefold():
                continue
            foot = self.tr("Seite {0}").format(e["page"] + 1) + f" · {kind}"
            if e["author"]:
                foot += f" · {e['author']}"
            short = text if len(text) < 160 else text[:157] + " …"
            item = QListWidgetItem(
                icon(_KINDS.get(e["kind"], ("message-square", ""))[0], "accent"),
                f"{short}{chr(10)}{foot}" if short else foot,
            )
            item.setData(_DATA, e)
            item.setToolTip(plain(text))
            self.list.addItem(item)
            if e["xref"] == here:
                self.list.setCurrentItem(item)
        self._stack.setCurrentIndex(1 if self._all else 0)

    def summary(self) -> str:
        lines, page = [], -1
        for e in self._all:
            if e["page"] != page:
                page = e["page"]
                lines += [""] * bool(lines) + [self.tr("Seite {0}").format(page + 1)]
            lines.append(f"- {self._kind(e)}: {self._line(e)}".removesuffix(": "))
        return chr(10).join(lines)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.summary())
        self.copy_all.setText("  " + self.tr("Kopiert"))

    def _menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if not item:
            return
        e, menu = item.data(_DATA), QMenu(self)
        if self.editable:
            menu.addAction(icon("pencil"), self.tr("Bearbeiten")).triggered.connect(
                lambda: self.edit_wanted.emit(e)
            )
        menu.addAction(icon("copy"), self.tr("Kopieren")).triggered.connect(
            lambda: QGuiApplication.clipboard().setText(self._line(e))
        )
        if self.editable:
            menu.addSeparator()
            menu.addAction(icon("trash-2"), self.tr("Löschen")).triggered.connect(
                lambda: self.delete_wanted.emit(e)
            )
        menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()


class Attachments(QWidget):
    """Files inside the document."""

    add_wanted = Signal()
    save_wanted = Signal(dict)
    delete_wanted = Signal(dict)

    def __init__(self):
        super().__init__()
        self.list = QListWidget()
        self.list.setObjectName("doubts")
        self.list.setWordWrap(True)
        self.list.setAccessibleName(self.tr("Anhänge"))
        self.list.setIconSize(QSize(theme.ICON_S, theme.ICON_S))
        self.list.itemActivated.connect(lambda i: self.save_wanted.emit(i.data(_DATA)))
        self.list.currentItemChanged.connect(lambda *_: self._sync())
        self._stack = QStackedWidget()
        self._stack.addWidget(_hint(self.tr("Dieses Dokument enthält keine angehängten Dateien.")))
        self._stack.addWidget(self.list)
        self.add = QPushButton(icon("plus"), self.tr("Datei"))
        self.add.setAccessibleName(self.tr("Datei anhängen"))
        self.add.clicked.connect(self.add_wanted)
        self.save = IconButton(icon_=icon("download"), label=self.tr("Anhang speichern"))
        self.save.clicked.connect(lambda: self._emit(self.save_wanted))
        self.remove = IconButton(icon_=icon("trash-2"), label=self.tr("Anhang entfernen"))
        self.remove.clicked.connect(lambda: self._emit(self.delete_wanted))
        row = QHBoxLayout()
        row.setContentsMargins(*[theme.SPACE_S] * 4)
        row.setSpacing(theme.SPACE_XS)
        row.addWidget(self.add)
        row.addStretch()
        row.addWidget(self.save)
        row.addWidget(self.remove)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._stack, 1)
        box.addLayout(row)
        self._editable = False
        self._sync()

    def set_entries(self, entries: list[dict]) -> None:
        self.list.clear()
        for e in entries:
            size = e["size"]
            foot = f"{size / 2**20:.1f} MB" if size >= 2**20 else f"{max(1, size // 1024)} kB"
            if e["page"] >= 0:
                foot += " · " + self.tr("Seite {0}").format(e["page"] + 1)
            item = QListWidgetItem(icon("paperclip", "accent"), f"{e['name']}{chr(10)}{foot}")
            item.setData(_DATA, e)
            item.setToolTip(plain(e["text"] or e["name"]))
            self.list.addItem(item)
        self._stack.setCurrentIndex(1 if entries else 0)
        self._sync()

    def set_editable(self, on: bool) -> None:
        self._editable = on
        self._sync()

    def _sync(self) -> None:
        item = self.list.currentItem()
        self.add.setEnabled(self._editable)
        self.save.setEnabled(item is not None)
        self.remove.setEnabled(bool(item and self._editable and item.data(_DATA)["page"] < 0))

    def _emit(self, signal) -> None:
        if item := self.list.currentItem():
            signal.emit(item.data(_DATA))


class SidePanel(QWidget):
    shown = Signal(int)

    def __init__(self, pages: PageList):
        super().__init__()
        self.setObjectName("sidePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.bookmarks, self.comments = Bookmarks(), Comments()
        self.attachments = Attachments()
        from .assistant import AssistantPanel

        self.assistant = AssistantPanel()
        self.outline = self.bookmarks.tree
        self._stack = QStackedWidget()
        for w in (pages, self.bookmarks, self.comments, self.attachments, self.assistant):
            self._stack.addWidget(w)
        head = QWidget(objectName="toolRow")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(head)
        row.setContentsMargins(theme.SPACE_S, theme.SPACE_XS, theme.SPACE_S, theme.SPACE_XS)
        row.setSpacing(theme.SPACE_XS)
        self._pages_tab = self._tab(self.tr("Seiten"), "files", PAGES)
        self._outline_tab = self._tab(self.tr("Lesezeichen"), "bookmark", BOOKMARKS)
        self.comments_tab = self._tab(self.tr("Kommentare"), "message-square", COMMENTS)
        self.attachments_tab = self._tab(self.tr("Anhänge"), "paperclip", ATTACHMENTS)
        self.assistant_tab = self._tab(self.tr("Assistent"), "sparkles", ASSISTANT)
        self._tabs = (self._pages_tab, self._outline_tab, self.comments_tab, self.attachments_tab,
                      self.assistant_tab)  # fmt: skip
        for tab in self._tabs:
            row.addWidget(tab)
            tab.toggled.connect(self._name)
        row.addStretch()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(head)
        box.addWidget(self._stack, 1)
        self._pages_tab.setChecked(True)

    def _tab(self, text: str, icon_name: str, n: int) -> QToolButton:
        """A picture; the chosen one also says its name if there is room."""
        button = QToolButton(text=f" {text}", checkable=True, autoExclusive=True)
        button.setProperty("role", "text")
        button.setIcon(icon(icon_name))
        button.setIconSize(QSize(theme.ICON_S, theme.ICON_S))
        button.setToolTip(text)
        button.setAccessibleName(text)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.clicked.connect(lambda: self.select(n))
        return button

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._name()

    def _name(self) -> None:
        style = Qt.ToolButtonStyle
        for tab in self._tabs:
            named = tab.isChecked() and self.width() >= NAMED
            tab.setToolButtonStyle(
                style.ToolButtonTextBesideIcon if named else style.ToolButtonIconOnly
            )

    @property
    def current(self) -> int:
        return self._stack.currentIndex()

    def select(self, n: int) -> None:
        self._tabs[n].setChecked(True)
        self._stack.setCurrentIndex(n)
        self.shown.emit(n)

    def set_outline(self, entries: list[dict]) -> None:
        self.bookmarks.set_entries(entries)

    def set_editable(self, on: bool) -> None:
        self.bookmarks.set_editable(on)
        self.comments.editable = on
        self.attachments.set_editable(on)
