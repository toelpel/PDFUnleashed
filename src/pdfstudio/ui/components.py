"""Reusable widgets. Anything that appears on more than one screen belongs here."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import icon


class CommandBar(QToolBar):
    """The compact ribbon: icon above label. Qt's extension menu handles narrow windows."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(title, parent)
        self.setObjectName("commandBar")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(theme.ICON_L, theme.ICON_L))
        self.setMovable(False)
        self.setFloatable(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)

    def add_command(self, action: QAction) -> None:
        self.addAction(action)
        button = self.widgetForAction(action)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setAccessibleName(action.iconText())

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Polish:
            # QToolBar reads its style sheet padding only on StyleChange.
            QCoreApplication.postEvent(self, QEvent(QEvent.Type.StyleChange))
            # Never elide labels; what does not fit moves into Qt's extension menu.
            for action in self.actions():
                button = self.widgetForAction(action)
                if isinstance(button, QToolButton):
                    button.ensurePolished()
                    button.setMinimumWidth(max(64, button.sizeHint().width()))
        handled = super().event(event)
        if event.type() == QEvent.Type.StyleChange:
            # Fusion's own overflow arrow is invisible on our themed background.
            more = self.findChild(QToolButton, "qt_toolbar_ext_button")
            if more:
                more.setIcon(icon("chevron-right"))
                more.setIconSize(QSize(theme.ICON_S, theme.ICON_S))
                more.setToolTip(self.tr("Weitere Befehle"))
                more.setAccessibleName(self.tr("Weitere Befehle"))
        return handled

    def add_spacer(self) -> None:
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.addWidget(spacer)


class IconButton(QToolButton):
    """Icon-only button. Always carries a tooltip and an accessible name."""

    def __init__(self, action: QAction | None = None, *, icon_: QIcon | None = None,
                 label: str = "", parent: QWidget | None = None):  # fmt: skip
        super().__init__(parent)
        self.setProperty("role", "icon")
        self.setIconSize(QSize(theme.ICON_S, theme.ICON_S))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if action:
            self.setDefaultAction(action)
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            label = action.text()
        else:
            self.setIcon(icon_)
            self.setToolTip(label)
        self.setAccessibleName(label)


def primary_button(text: str, icon_name: str) -> QPushButton:
    button = QPushButton(icon(icon_name, "on_accent"), f"  {text}")
    button.setProperty("role", "primary")
    button.setIconSize(QSize(theme.ICON_M, theme.ICON_M))
    button.setMinimumHeight(40)
    button.setAccessibleName(text)
    return button


def label(text: str, role: str | None = None) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    return w


class MessageBar(QFrame):
    """Inline message with icon and text (never colour alone), as in Fluent's InfoBar."""

    _ICONS: ClassVar = {
        "error": "circle-alert",
        "warning": "triangle-alert",
        "info": "info",
        "success": "check",
    }

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("messageBar")
        row = QHBoxLayout(self)
        row.setContentsMargins(theme.SPACE_M, theme.SPACE_S, theme.SPACE_S, theme.SPACE_S)
        row.setSpacing(theme.SPACE_S)
        self._icon, self._text = QLabel(), QLabel(wordWrap=True)
        self._close = IconButton(icon_=icon("x"), label=self.tr("Meldung schliessen"))
        self._close.clicked.connect(self.hide)
        row.addWidget(self._icon)
        row.addWidget(self._text, 1)
        self._action = QPushButton()
        self._action.clicked.connect(self._act)
        row.addWidget(self._action)
        row.addWidget(self._close)
        self._then: Callable[[], None] | None = None
        self._severity = "info"
        self.hide()

    def _act(self) -> None:
        self.hide()
        if self._then:
            self._then()

    def show_message(
        self, severity: str, text: str, action: tuple[str, Callable[[], None]] | None = None
    ) -> None:
        self._action.setVisible(action is not None)
        self._action.setText(action[0] if action else "")
        self._then = action[1] if action else None
        self._severity = severity
        self.setProperty("severity", severity)
        self.style().polish(self)
        self._text.setText(text)
        self.setAccessibleName(text)
        self.refresh_icons()
        self.show()

    def text(self) -> str:
        return self._text.text()

    def refresh_icons(self) -> None:
        role = {"error": "error", "warning": "warning", "success": "success"}.get(
            self._severity, "accent"
        )
        size = QSize(theme.ICON_M, theme.ICON_M)
        self._icon.setPixmap(
            icon(self._ICONS[self._severity], role).pixmap(size, self.devicePixelRatioF())
        )


class EmptyState(QWidget):
    """Shown when no document is open: one clear action, a drop target, recent files."""

    open_requested = Signal()
    file_chosen = Signal(Path)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*[theme.SPACE_XXL] * 4)
        self._zone = QFrame(objectName="dropZone")
        self._zone.setMaximumSize(720, 360)
        box = QVBoxLayout(self._zone)
        box.setContentsMargins(*[theme.SPACE_XXL] * 4)
        box.setSpacing(theme.SPACE_S)
        self._picture = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        title = label(self.tr("PDF-Dateien hierher ziehen und ablegen"), "title")
        hint = label(self.tr("oder eine Datei von diesem Computer öffnen"), "secondary")
        button = primary_button(self.tr("PDF öffnen"), "folder-open")
        button.clicked.connect(self.open_requested)
        self.setFocusProxy(button)
        box.addStretch()
        box.addWidget(self._picture)
        for w in (title, hint):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.setWordWrap(True)
            box.addWidget(w)
        box.addSpacing(theme.SPACE_M)
        box.addWidget(button, 0, Qt.AlignmentFlag.AlignCenter)
        box.addStretch()
        centre = QHBoxLayout()
        centre.addStretch(1)
        centre.addWidget(self._zone, 100)
        centre.addStretch(1)
        outer.addStretch(1)
        outer.addLayout(centre, 100)
        outer.addWidget(self._build_recent(), 100)
        outer.addStretch(1)
        self.refresh_icons()

    def _build_recent(self) -> QWidget:
        self._recent = QListWidget(objectName="recent")
        self._recent.setAccessibleName(self.tr("Zuletzt verwendet"))
        self._recent.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        for signal in (self._recent.itemClicked, self._recent.itemActivated):
            signal.connect(self._choose)
        column = QWidget()
        column.setMaximumWidth(720)
        box = QVBoxLayout(column)
        box.setContentsMargins(0, theme.SPACE_M, 0, 0)
        box.setSpacing(theme.SPACE_S)
        box.addWidget(label(self.tr("Zuletzt verwendet"), "heading"))
        box.addWidget(self._recent, 1)
        self._recent_area = QWidget()
        row = QHBoxLayout(self._recent_area)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(column, 100)
        row.addStretch(1)
        return self._recent_area

    def _choose(self, item: QListWidgetItem) -> None:
        # Clicking with the mouse activates too on some systems: open once.
        self._recent.clearSelection()
        self.file_chosen.emit(Path(item.data(Qt.ItemDataRole.UserRole)))

    def set_recent(self, paths: list[Path]) -> None:
        self._recent.clear()
        for path in paths:
            item = QListWidgetItem(icon("file-text", "accent"), f"{path.name}   –   {path.parent}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self._recent.addItem(item)
        self._recent_area.setVisible(bool(paths))

    def set_drop_active(self, active: bool) -> None:
        self._zone.setProperty("active", "true" if active else "false")
        self._zone.style().polish(self._zone)

    def refresh_icons(self) -> None:
        self._picture.setPixmap(
            icon("file-up", "accent").pixmap(QSize(48, 48), self.devicePixelRatioF())
        )
