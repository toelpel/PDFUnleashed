"""Reusable widgets. Anything that appears on more than one screen belongs here."""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from PySide6 import QtGui
from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QWidget,
)

from . import theme
from .icons import icon


def on_top(widget: QWidget) -> None:
    """For what floats over a page: its own cursor instead of the page's, and clicks end here."""
    widget.setCursor(Qt.CursorShape.ArrowCursor)
    widget.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)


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


def plain(text: str) -> str:
    """Text from a document, for a tooltip: shown as it is, even where it looks like HTML."""
    return (
        QtGui.Qt.convertFromPlainText(text, QtGui.Qt.WhiteSpaceMode.WhiteSpaceNormal)
        if text
        else ""
    )


def label(text: str, role: str | None = None) -> QLabel:
    """Plain text: Qt would take a title like «<img src=//server/a>» for HTML and fetch the picture."""
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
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
        self._text.setTextFormat(Qt.TextFormat.PlainText)  # messages name documents and their parts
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
