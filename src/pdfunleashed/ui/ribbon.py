"""The head of the window: file menu, quick access, one tab per task, command search.

The place of a command never changes: a tab shows the tools for one kind of work, and saving,
undoing and searching stay in reach on every tab (reference: mockups 02 to 05).
"""

from __future__ import annotations

from PySide6.QtCore import QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .actions import ActionRegistry
from .components import CommandBar, IconButton
from .icons import icon

# Each tab is one kind of work, its groups run from choosing a tool to the result. Start repeats
# the most frequent commands of the other tabs; apart from that, every command has one home.
TABS: dict[str, tuple[str, tuple[tuple[str, ...], ...]]] = {
    "start": ("&Start", (
        ("open", "save", "print"), ("select", "hand"),
        ("edit_tool", "add_text", "highlight", "note"), ("fill", "sign"), ("find", "ocr_all"),
    )),
    "edit": ("&Bearbeiten", (
        ("edit_tool", "replace"), ("add_text", "add_image"),
        ("rect", "ellipse", "line", "arrow", "ink"), ("fill", "tick", "sign"), ("form_fields",),
    )),
    "comment": ("&Kommentieren", (
        ("select",), ("highlight", "underline", "strikeout"), ("note", "stamp", "ink"),
        ("comments",),
    )),
    "pages": ("S&eiten", (
        ("rotate_left", "rotate_right", "turn"), ("insert_pages", "delete_pages"),
        ("page_text",), ("crop", "page_size"), ("split", "merge", "export"),
    )),
    "ocr": ("Sca&n", (
        ("ocr_all", "ocr_page", "ocr_area"), ("clean_scan", "rebuild"), ("ocr_remove",),
    )),
    "protect": ("S&chützen", (
        ("select",), ("redact", "redact_find", "redact_apply"), ("protect", "unprotect"),
        ("signing",), ("share_check", "accessibility"),
    )),
    "extras": ("E&xtras", (
        ("select", "area"), ("measure",), ("table", "bills", "compare"), ("shrink", "pdfa"),
        ("batch",),
    )),
    "view": ("&Ansicht", (
        ("zoom_100", "fit_page", "fit_width"),
        ("continuous", "spread", "sidebar"), ("side_by_side", "colours", "read_aloud"),
        ("present", "fullscreen"),
    )),
}  # fmt: skip


# Buttons that only open a menu.
NARROW = 780  # logical pixels
MENUS = {"insert_pages", "page_text", "spread", "colours", "bills", "signing"}


class CommandSearch(QLineEdit):
    """Finds a command by its name and runs it."""

    left = Signal()  # the focus is elsewhere

    def __init__(self, actions: ActionRegistry):
        super().__init__()
        self._actions = actions
        self._found: dict[str, QAction] = {}
        self.setPlaceholderText(self.tr("Funktion suchen (Ctrl+K)"))
        self.setAccessibleName(self.tr("Funktion suchen"))
        self.setClearButtonEnabled(True)
        self._model = QStringListModel(self)
        completer = QCompleter(self._model, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setMaxVisibleItems(10)
        completer.activated.connect(self._run)
        self.setCompleter(completer)
        self.returnPressed.connect(self._run_first)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._found = {}
        for name in self._actions.names():
            action = self._actions[name]
            if action.isEnabled() and name not in MENUS:
                keys = action.shortcut().toString(action.shortcut().SequenceFormat.NativeText)
                text = action.text().removesuffix("…").rstrip()
                self._found[f"{text}   {keys}" if keys else text] = action
        self._model.setStringList(sorted(self._found, key=str.casefold))

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.left.emit()

    def _run_first(self) -> None:
        completer = self.completer()
        if self.text() and completer.setCurrentRow(0):
            self._run(completer.currentCompletion())

    def _run(self, text: str) -> None:
        action = self._found.get(text)
        # The completer writes into the field after this signal.
        QTimer.singleShot(0, self.clear)
        if action and action.isEnabled():
            self.clearFocus()
            QTimer.singleShot(0, action.trigger)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clear()
            self.clearFocus()
        else:
            super().keyPressEvent(event)


class Ribbon(QWidget):
    tab_changed = Signal(str)

    def __init__(self, actions: ActionRegistry, file_menu: QMenu):
        super().__init__()
        self.setObjectName("ribbon")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.file = QToolButton(text=self.tr("&Datei"))
        self.file.setObjectName("fileButton")
        self.file.setMenu(file_menu)
        self.file.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.file.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.tabs = QTabBar(objectName="ribbonTabs")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setAccessibleName(self.tr("Aufgaben"))
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.bars: dict[str, CommandBar] = {}
        for name, (text, groups) in TABS.items():
            self.tabs.addTab(QIcon(), self.tr(text))
            bar = CommandBar(text.replace("&", ""))
            known = set(actions.names())
            used = [[c for c in group if c in known] for group in groups]
            for i, group in enumerate(g for g in used if g):
                if i:
                    bar.addSeparator()
                for command in group:
                    bar.add_command(actions[command])
            self.bars[name] = bar
            self.stack.addWidget(bar)
        self.search = CommandSearch(actions)
        self.search.setMaximumWidth(240)
        self.search.setMinimumWidth(120)
        quick = [IconButton(actions[n]) for n in ("save", "undo", "redo")]
        theme_button = IconButton(icon_=icon("sun-moon"), label=self.tr("Hell/Dunkel umschalten"))
        theme_button.clicked.connect(actions["theme"].trigger)

        self._head = QWidget(objectName="ribbonHead")
        row = QHBoxLayout(self._head)
        row.setContentsMargins(theme.SPACE_S, theme.SPACE_XS, theme.SPACE_S, 0)
        row.setSpacing(theme.SPACE_XS)
        row.addWidget(self.file)
        for button in quick:
            row.addWidget(button)
        row.addSpacing(theme.SPACE_S)
        row.addWidget(self.tabs)
        row.addStretch(1)
        row.addWidget(self.search, 2)
        row.addWidget(theme_button)
        self._row = row
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self._head)
        box.addWidget(self.stack)
        self.tabs.currentChanged.connect(self._changed)
        self.search.left.connect(self._make_room)

    @property
    def tab(self) -> str:
        return list(TABS)[self.tabs.currentIndex()]

    def add_notice(self, button: QToolButton) -> None:
        """Something to know that is not about the document, at the right end."""
        self._row.insertWidget(self._row.count() - 1, button)

    def set_tab(self, name: str) -> None:
        self.tabs.setCurrentIndex(list(TABS).index(name))

    def _changed(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.tab_changed.emit(self.tab)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._make_room()

    def focus_search(self) -> None:
        self.search.show()
        self.search.setFocus()

    def _make_room(self) -> None:
        """In a narrow window the tabs matter more; Ctrl+K still brings the search back."""
        self.search.setVisible(self.width() >= NARROW or self.search.hasFocus())

    def set_document_open(self, is_open: bool) -> None:
        self.tabs.setVisible(is_open)
        self.stack.setVisible(is_open)

    def add_menu(self, command: str, menu: QMenu, *, only: bool = False) -> None:
        """Give a command on the ribbon an arrow with choices; ``only``: it is just the choices."""
        mode = QToolButton.ToolButtonPopupMode
        for bar in self.bars.values():
            for action in bar.actions():
                if action.objectName() == command:
                    button = bar.widgetForAction(action)
                    button.setMenu(menu)
                    button.setPopupMode(mode.InstantPopup if only else mode.MenuButtonPopup)
