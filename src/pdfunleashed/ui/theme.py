"""Single source of visual truth: tokens, palette and stylesheet for light and dark mode.

Widgets never contain colour literals. They use object names / dynamic properties that the
stylesheet below knows, or read :func:`tokens` when they paint themselves.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from importlib import resources
from string import Template

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


class ThemeMode(Enum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class Tokens:
    app_bg: str
    panel: str
    canvas: str
    text: str
    text_secondary: str
    text_disabled: str
    border: str
    border_control: str  # interactive outlines need 3:1 against the panel (WCAG 1.4.11)
    accent: str
    accent_hover: str
    accent_pressed: str
    on_accent: str
    selection: str
    hover: str
    pressed: str
    success: str
    warning: str
    error: str
    warning_bg: str
    error_bg: str


LIGHT = Tokens(
    app_bg="#F5F7FA", panel="#FFFFFF", canvas="#E4E9F0", text="#172337",
    text_secondary="#526174", text_disabled="#8B97A8", border="#D5DDE8",
    border_control="#7D8A9C", accent="#0866D9", accent_hover="#0757BA",
    accent_pressed="#064998", on_accent="#FFFFFF", selection="#DCEBFF", hover="#EAF0F8",
    pressed="#D5E0EE", success="#167A42", warning="#9B5800", error="#B42318",
    warning_bg="#FFF6E5", error_bg="#FEEFED",
)  # fmt: skip
DARK = Tokens(
    app_bg="#171B22", panel="#222832", canvas="#303641", text="#EDF1F7",
    text_secondary="#B0BDCD", text_disabled="#6E7B8D", border="#465264",
    border_control="#7F8DA1", accent="#75B4FF", accent_hover="#93C4FF",
    accent_pressed="#5A9EF0", on_accent="#0B1522", selection="#243E61", hover="#2D3542",
    pressed="#384252", success="#74D99D", warning="#FFC36B", error="#FF9690",
    warning_bg="#3A2F1C", error_bg="#402523",
)  # fmt: skip

# Search hits sit on the white page in both themes.
GUIDE = "#E5198A"  # alignment guides while moving things
# Recognised words: background and underline, on white paper in both themes.
OCR = {"good": ("#E3F5E9", "#167A42"), "unsure": ("#FFEBC2", "#9B5800"),
       "doubtful": ("#FFD6D1", "#B42318")}  # fmt: skip
SEPIA, NIGHT = "#F8EED8", "#1D222B"  # page colours for reading
HIT, HIT_CURRENT = "#FFEFA8", "#FFC466"

SPACE_XS, SPACE_S, SPACE_M, SPACE_L, SPACE_XL, SPACE_XXL = 4, 8, 12, 16, 24, 32
RADIUS = 6
CONTROL_HEIGHT = 32
ICON_S, ICON_M, ICON_L = 16, 20, 24
FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI"]
FONT_PX, FONT_HEADING_PX, FONT_TITLE_PX = 13, 15, 26

_QSS = Template("""
* { font-size: ${font_px}px; }
QMainWindow, QWidget#shell { background: $app_bg; color: $text; }
QWidget { color: $text; }
QLabel[role="title"] { font-size: ${title_px}px; font-weight: 600; }
QLabel[role="secondary"] { color: $text_secondary; }
QLabel[role="error"] { color: $error; }
QFrame[role="rule"] { border: none; border-top: 1px solid $border; max-height: 1px; }
QLabel[role="heading"] { font-size: ${heading_px}px; font-weight: 600; }
QLabel[role="subheading"] { font-weight: 600; }

QToolBar#commandBar {
    background: $panel; border: none; border-bottom: 1px solid $border;
    padding: 6px 8px; spacing: 2px;
}
QToolBar#commandBar::separator { background: $border; width: 1px; margin: 8px 6px; }
QToolBar#commandBar QToolButton {
    background: transparent; border: 1px solid transparent; border-radius: ${radius}px;
    padding: 6px 10px 5px 10px; color: $text;
}
QToolBar#commandBar QToolBarExtension {
    background: $hover; border: none; border-radius: 4px; padding: 0px;
}
QToolButton[role="icon"] {
    background: transparent; border: 1px solid transparent; border-radius: ${radius}px;
    padding: 0px; min-width: ${icon_button}px; max-width: ${icon_button}px;
    min-height: ${icon_button}px; max-height: ${icon_button}px;
}
QToolBar#commandBar QToolButton:hover, QToolButton[role="icon"]:hover { background: $hover; }
QToolBar#commandBar QToolButton::menu-button {
    background: transparent; border: none; width: 16px;
}
QToolBar#commandBar QToolButton:pressed, QToolButton[role="icon"]:pressed { background: $pressed; }
QToolBar#commandBar QToolButton:checked { background: $selection; color: $accent_hover; }
QToolBar#commandBar QToolButton:focus, QToolButton[role="icon"]:focus { border-color: $accent; }
QToolBar#commandBar QToolButton:disabled { color: $text_disabled; background: transparent; }

QPushButton {
    background: $panel; color: $text; border: 1px solid $border_control;
    border-radius: ${radius}px; min-height: ${control_inner}px; padding: 0px 16px;
}
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $pressed; }
QPushButton:focus { border: 2px solid $accent; padding: 0px 15px; }
QPushButton:disabled { color: $text_disabled; border-color: $border; }
QPushButton[role="primary"], QPushButton:default {
    background: $accent; color: $on_accent; border: 1px solid $accent;
}
QPushButton[role="primary"] { font-weight: 600; }
QPushButton[role="primary"]:hover, QPushButton:default:hover { background: $accent_hover; }
QPushButton[role="primary"]:pressed, QPushButton:default:pressed { background: $accent_pressed; }
QPushButton[role="primary"]:disabled, QPushButton:default:disabled {
    background: $panel; color: $text_disabled; border-color: $border;
}
QPushButton[role="primary"]:focus { border: 2px solid $text; }

QWidget#ribbon { background: $panel; }
QToolButton#fileButton {
    background: $accent; color: $on_accent; border: 2px solid $accent; border-radius: ${radius}px;
    padding: 4px 14px; font-weight: 600;
}
QToolButton#fileButton:hover { background: $accent_hover; border-color: $accent_hover; }
QToolButton#fileButton:focus { border-color: $text; }
QToolButton#fileButton::menu-indicator { image: none; }
QTabBar#ribbonTabs::tab {
    background: transparent; color: $text; border: none; border-bottom: 3px solid transparent;
    border-radius: 0px; padding: 8px 14px 6px 14px; min-width: 0px;
}
QTabBar#ribbonTabs::tab:hover:!selected { background: $hover; }
QTabBar#ribbonTabs::tab:selected {
    background: transparent; color: $accent_hover; border-bottom: 3px solid $accent;
    font-weight: 600;
}
QTabBar#ribbonTabs::tab:selected:focus { background: $selection; }
QPushButton#suggestion { text-align: left; }
QPushButton[role="swatch"] { padding: 0px; min-height: 28px; border: 1px solid transparent; }
QPushButton[role="swatch"]:hover, QPushButton[role="swatch"]:focus { border-color: $accent; }
QComboBox {
    background: $panel; color: $text; border: 1px solid $border_control; border-radius: 4px;
    padding: 0px 8px; min-height: 24px; min-width: 64px;
}
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url("$chevron"); width: 14px; height: 14px; }
QComboBox:focus { border: 2px solid $accent; }
QDialog QComboBox { min-height: 30px; }
QComboBox QAbstractItemView { background: $panel; border: 1px solid $border; }
QToolButton[role="icon"]:checked { background: $selection; }
QWidget#tabRow { background: $app_bg; border-bottom: 1px solid $border; }
QTabBar { background: transparent; qproperty-drawBase: 0; }
QTabBar::tab {
    background: transparent; color: $text_secondary; border: 1px solid transparent;
    border-top-left-radius: ${radius}px; border-top-right-radius: ${radius}px;
    padding: 8px 8px 8px 12px; min-width: 120px; max-width: 240px;
}
QTabBar::tab:hover:!selected { background: $hover; }
QTabBar::tab:selected {
    background: $panel; color: $text; border-color: $border;
    border-bottom-color: $panel;
}
QTabBar::tab:selected:focus { text-decoration: underline; border-color: $accent; }

QLineEdit, QSpinBox, QDoubleSpinBox {
    background: $panel; color: $text; border: 1px solid $border_control;
    border-radius: 4px; padding: 0px 8px; min-height: 24px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QLineEdit:focus, QSpinBox:focus { border: 2px solid $accent; padding: 0px 7px; }
QLineEdit:disabled, QSpinBox:disabled { color: $text_disabled; border-color: $border; }

QWidget#statusBar { background: $panel; border-top: 1px solid $border; }
QSlider { min-height: 22px; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: $border_control; }
QSlider::sub-page:horizontal { height: 4px; border-radius: 2px; background: $accent; }
QSlider::handle:horizontal {
    width: 14px; height: 14px; margin: -6px 0; border-radius: 8px;
    background: $panel; border: 2px solid $accent;
}
QSlider::handle:horizontal:hover { background: $selection; }
QSlider::handle:horizontal:focus { background: $accent; }
QSlider::sub-page:horizontal:disabled { background: $border; }
QSlider::groove:horizontal:disabled { background: $border; }
QSlider::handle:horizontal:disabled { border-color: $border; }

QFrame#messageBar {
    border: 1px solid $border; border-radius: ${radius}px; background: $panel; margin: 8px 12px;
}
QFrame#messageBar[severity="error"] { background: $error_bg; border-color: $error; }
QFrame#messageBar[severity="success"] { border-color: $success; }
QFrame#messageBar[severity="warning"] { background: $warning_bg; border-color: $warning; }

QFrame#dropZone {
    background: $panel; border: 2px dashed $border_control; border-radius: 8px;
}
QFrame#dropZone[active="true"] { background: $selection; border-color: $accent; }

QFrame#card { background: $panel; border: 1px solid $border; border-radius: 8px; }
QToolButton[role="tile"] {
    background: $panel; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 12px 8px 10px 8px; min-width: 116px; min-height: 50px;
}
QToolButton[role="tile"]:hover { background: $hover; border-color: $border_control; }
QToolButton[role="tile"]:pressed { background: $pressed; }
QToolButton[role="tile"]:focus { border-color: $accent; }
QTreeView#files { background: $panel; }
QTreeView#files::item { padding: 7px 4px; border-bottom: 1px solid $border; }
QTreeView#files::item:hover { background: $hover; }
QHeaderView { background: $panel; border: none; }
QHeaderView::section {
    background: $panel; color: $text_secondary; border: none; border-bottom: 1px solid $border;
    padding: 6px 4px;
}

QScrollBar:vertical { background: transparent; width: 14px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 14px; margin: 0; }
QScrollBar::handle { background: $border_control; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 32px; margin: 2px 3px; }
QScrollBar::handle:horizontal { min-width: 32px; margin: 3px 2px; }
QScrollBar::handle:hover { background: $text_secondary; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QMenuBar { background: $panel; color: $text; padding: 2px 4px; }
QMenuBar::item { background: transparent; padding: 5px 10px; border-radius: 4px; }
QMenuBar::item:selected { background: $hover; }
QMenuBar::item:pressed { background: $selection; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }

QFrame#bubble {
    background: $panel; border: 1px solid $border_control; border-radius: 8px;
}
QTextEdit#paragraph {
    background: #FFFFFF; color: #101828; border: 1px solid $border_control; border-radius: 4px;
    selection-background-color: $accent; selection-color: #FFFFFF;
}
QTextEdit#paragraph:focus { border: 2px solid $accent; }
QFrame#inkPad { background: #FFFFFF; border: 1px solid $border_control; border-radius: 8px; }
QLabel#paper { background: #FFFFFF; border: 1px solid $border; border-radius: 4px; }
QListWidget#doubts { background: $panel; }
QListWidget#doubts::item { padding: 6px 4px; border-radius: 4px; }
QListWidget#doubts::item:hover { background: $hover; }
QListWidget#doubts::item:selected { background: $selection; color: $text; }
QProgressBar { background: $border; border: none; border-radius: 3px; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }
QFrame#fieldEditor { background: transparent; border: none; }
QFrame#boxEditor { background: #FFFFFF; border: 1px dashed $accent; }
QWidget#sidePanel { background: $panel; }
QFrame#objectPanel { background: $panel; border: none; border-left: 1px solid $border; }
QWidget#toolRow { background: $panel; border-bottom: 1px solid $border; }
QSplitter::handle { background: $border; }
QListView, QTreeView { background: $app_bg; color: $text; border: none; outline: none; }
QTreeView::item { padding: 4px 2px; }
QTreeView::item:selected { background: $selection; color: $text; }
QListView#recent { background: $panel; border: 1px solid $border; border-radius: 8px; padding: 4px; }
QListView#recent::item { padding: 6px 8px; border-radius: 4px; }
QListView#recent::item:hover { background: $hover; }
QListView#recent::item:selected { background: $selection; color: $text; }
QToolButton[role="text"] {
    background: transparent; color: $text; border: 1px solid transparent;
    border-radius: ${radius}px; padding: 4px 8px; min-height: 22px;
}
QToolButton[role="text"]:hover { background: $hover; }
QToolButton[role="text"]:checked { background: $selection; color: $accent_hover; }
QToolButton[role="text"]:focus { border-color: $accent; }
QToolButton[role="text"]:disabled { color: $text_disabled; }
QToolButton[role="text"]::menu-indicator { image: none; }

QDialog { background: $app_bg; }
QMenu { background: $panel; border: 1px solid $border; border-radius: ${radius}px; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 4px; }
QMenu::item:selected { background: $selection; color: $text; }
QMenu::item:disabled { color: $text_disabled; }
QToolTip { background: $panel; color: $text; border: 1px solid $border_control; padding: 4px 6px; }
""")


def stylesheet(t: Tokens) -> str:
    values = {name: getattr(t, name) for name in Tokens.__dataclass_fields__}
    return _QSS.substitute(
        values, font_px=FONT_PX, title_px=FONT_TITLE_PX, heading_px=FONT_HEADING_PX, radius=RADIUS,
        chevron=(
            resources.files("pdfunleashed") / "resources" / "icons"
            / f"combo-{'dark' if t is DARK else 'light'}.svg"
        ).as_posix(),
        icon_button=CONTROL_HEIGHT - 2, control_inner=CONTROL_HEIGHT - 2,
    )  # fmt: skip


def _palette(t: Tokens) -> QPalette:
    p = QPalette()
    role, group = QPalette.ColorRole, QPalette.ColorGroup
    for r, c in (
        (role.Window, t.app_bg), (role.Base, t.panel), (role.AlternateBase, t.app_bg),
        (role.Button, t.panel), (role.ToolTipBase, t.panel), (role.WindowText, t.text),
        (role.Text, t.text), (role.ButtonText, t.text), (role.ToolTipText, t.text),
        (role.Highlight, t.accent), (role.HighlightedText, t.on_accent), (role.Link, t.accent),
        (role.PlaceholderText, t.text_secondary), (role.Mid, t.border),
    ):  # fmt: skip
        p.setColor(r, QColor(c))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(group.Disabled, r, QColor(t.text_disabled))
    return p


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self, app: QApplication, mode: ThemeMode = ThemeMode.SYSTEM):
        super().__init__(app)
        self._app = app
        self._mode = mode
        app.setStyle("Fusion")
        font = QFont(FONT_FAMILIES)
        font.setPixelSize(FONT_PX)
        app.setFont(font)
        # Only fires for real OS changes: in LIGHT/DARK mode Qt reports our own override.
        app.styleHints().colorSchemeChanged.connect(self._apply)
        self.set_mode(mode)

    @property
    def mode(self) -> ThemeMode:
        return self._mode

    @property
    def is_dark(self) -> bool:
        return self._app.styleHints().colorScheme() == Qt.ColorScheme.Dark

    def set_mode(self, mode: ThemeMode) -> None:
        self._mode = mode
        hints = self._app.styleHints()
        if mode is ThemeMode.SYSTEM:
            hints.unsetColorScheme()
        else:
            hints.setColorScheme(
                Qt.ColorScheme.Dark if mode is ThemeMode.DARK else Qt.ColorScheme.Light
            )
        self._apply()

    def _apply(self, *_args) -> None:
        global _current
        dark = self._mode is ThemeMode.DARK or (self._mode is ThemeMode.SYSTEM and self.is_dark)
        _current = DARK if dark else LIGHT
        self._app.setPalette(_palette(_current))
        self._app.setStyleSheet(stylesheet(_current))
        self.changed.emit()


_current = LIGHT


def tokens() -> Tokens:
    return _current


def contrast(a: str, b: str) -> float:
    """WCAG 2 contrast ratio."""

    def luminance(colour: str) -> float:
        rgb = QColor(colour).getRgbF()[:3]
        lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
