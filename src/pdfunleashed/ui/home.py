"""The start page: open, create, drop, and the files used last (reference: mockup 01)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QLocale, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import label, primary_button
from .icons import icon

_PATH = Qt.ItemDataRole.UserRole


@dataclass(frozen=True)
class Recent:
    path: Path
    opened: datetime | None = None
    pinned: bool = False


def when(opened: datetime | None, today: date) -> str:
    """«Heute, 14:28» as people say it."""
    if opened is None:
        return ""
    time = f"{opened:%H:%M}"
    if opened.date() == today:
        return HomePage.tr("Heute, {0}").format(time)
    if opened.date() == today - timedelta(days=1):
        return HomePage.tr("Gestern, {0}").format(time)
    return f"{opened:%d.%m.%Y}"


def size_of(path: Path) -> str:
    if str(path).startswith("\\\\"):
        return ""  # asking an unreachable network drive would freeze the window
    try:
        return QLocale().formattedDataSize(path.stat().st_size, 1)
    except OSError:
        return "–"


class HomePage(QWidget):
    command = Signal(str)
    file_chosen = Signal(Path)
    forget = Signal(Path)
    pin = Signal(Path, bool)
    resume = Signal()

    def __init__(self, tools: list[tuple[str, str, str]]):
        """``tools``: command, text and icon of the tiles."""
        super().__init__()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(theme.SPACE_XL, theme.SPACE_L, theme.SPACE_XL, theme.SPACE_L)
        column = QWidget()
        column.setMaximumWidth(1080)
        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        box = QVBoxLayout(column)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.SPACE_L)

        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label(self.tr("Willkommen bei PDF Unleashed"), "title"))
        hint = label(self.tr("Öffnen, bearbeiten, ordnen. Alles bleibt auf diesem Computer."),
                     "secondary")  # fmt: skip
        hint.setWordWrap(True)
        head.addWidget(hint)
        box.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(theme.SPACE_S)
        open_ = primary_button(self.tr("PDF öffnen"), "folder-open")
        open_.clicked.connect(lambda: self.command.emit("open"))
        new = QPushButton(icon("file-plus"), "  " + self.tr("Neues Dokument"))
        new.setMinimumHeight(40)
        new.setIconSize(QSize(theme.ICON_M, theme.ICON_M))
        new.clicked.connect(lambda: self.command.emit("new"))
        row.addWidget(open_)
        row.addWidget(new)
        self._resume = QPushButton(icon("clock"), "")
        self._resume.setMinimumHeight(40)
        self._resume.setIconSize(QSize(theme.ICON_M, theme.ICON_M))
        self._resume.clicked.connect(self.resume)
        self._resume.hide()
        row.addWidget(self._resume)
        row.addStretch()
        box.addLayout(row)
        self.setFocusProxy(open_)

        self._grid = QGridLayout()
        self._grid.setSpacing(theme.SPACE_S)
        self._tiles = [self._tile(*tool) for tool in tools]
        self._columns = 0
        self._place_tiles()
        box.addLayout(self._grid)

        self._zone = QFrame(objectName="dropZone")
        self._zone.setMinimumHeight(84)
        strip = QHBoxLayout(self._zone)
        strip.setSpacing(theme.SPACE_L)
        strip.addStretch()
        self._picture = QLabel()
        strip.addWidget(self._picture)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(label(self.tr("PDFs oder Bilder hierher ziehen"), "heading"))
        texts.addWidget(label(self.tr("Bilder werden zu einem neuen PDF."), "secondary"))
        strip.addLayout(texts)
        strip.addStretch()
        box.addWidget(self._zone)

        self._recent_area = QFrame(objectName="card")
        card = QVBoxLayout(self._recent_area)
        card.setContentsMargins(*[theme.SPACE_M] * 4)
        card.addWidget(label(self.tr("Zuletzt verwendet"), "heading"))
        self._recent = QTreeWidget(objectName="files")
        self._recent.setRootIsDecorated(False)
        self._recent.setUniformRowHeights(True)
        self._recent.setAccessibleName(self.tr("Zuletzt verwendet"))
        self._recent.setHeaderLabels(
            [self.tr("Name"), self.tr("Speicherort"), self.tr("Geöffnet"), self.tr("Grösse")]
        )
        self._recent.setIconSize(QSize(theme.ICON_M, theme.ICON_M))
        self._recent.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._recent.customContextMenuRequested.connect(self._menu)
        header = self._recent.header()
        header.setSectionsMovable(False)
        header.setStretchLastSection(False)
        mode = QHeaderView.ResizeMode
        for i, how in enumerate((mode.Stretch, mode.Stretch, mode.ResizeToContents,
                                 mode.ResizeToContents)):  # fmt: skip
            header.setSectionResizeMode(i, how)
        self._recent.itemClicked.connect(self._choose)
        self._recent.itemActivated.connect(self._choose)
        self._choosing = False
        card.addWidget(self._recent, 1)
        box.addWidget(self._recent_area, 1)
        self._spring = QWidget()
        box.addWidget(self._spring, 1)
        self._files: list[Recent] = []
        self.refresh_icons()

    def _place_tiles(self) -> None:
        """As many side by side as there is room for, in rows of about the same length."""
        step = 146
        room = min(len(self._tiles), max(3, (min(self.width(), 1120) - 48) // step))
        rows = -(-len(self._tiles) // room)
        columns = -(-len(self._tiles) // rows)
        if columns == self._columns:
            return
        self._grid.setColumnStretch(self._columns, 0)
        self._columns = columns
        for i, tile in enumerate(self._tiles):
            self._grid.addWidget(tile, i // columns, i % columns)
        self._grid.setColumnStretch(columns, 1)

    def _tile(self, name: str, text: str, icon_name: str) -> QToolButton:
        button = QToolButton(text=text)
        button.setProperty("role", "tile")
        button.setIcon(icon(icon_name, "accent"))
        button.setIconSize(QSize(theme.ICON_L, theme.ICON_L))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setAccessibleName(text)
        button.clicked.connect(lambda: self.command.emit(name))
        return button

    # ------------------------------------------------------------ recent files
    def set_recent(self, files: list[Recent]) -> None:
        self._files = files
        self._recent.clear()
        today = date.today()
        for f in sorted(files, key=lambda f: not f.pinned):
            item = QTreeWidgetItem(
                [f.path.name, str(f.path.parent), when(f.opened, today), size_of(f.path)]
            )
            item.setIcon(0, icon("pin" if f.pinned else "file-text", "accent"))
            item.setData(0, _PATH, (str(f.path), f.pinned))
            for i in range(4):
                item.setToolTip(i, str(f.path))
            item.setSizeHint(0, QSize(0, 36))
            self._recent.addTopLevelItem(item)
        self._recent_area.setVisible(bool(files))
        self._spring.setVisible(not files)

    def set_session(self, files: list[Path]) -> None:
        """Documents that were open when the program was closed."""
        n = len(files)
        self._resume.setVisible(n > 0)
        text = self.tr("Weiterarbeiten: {0}").format(files[0].stem[:40] if files else "")
        if n > 1:
            text = self.tr("Weiterarbeiten: {0} Dokumente").format(n)
        self._resume.setText("  " + text.replace("&", "&&"))
        self._resume.setToolTip(chr(10).join(p.name for p in files))

    def _choose(self, item: QTreeWidgetItem) -> None:
        # Clicking with the mouse activates too on some systems: open once.
        self._recent.clearSelection()
        self.file_chosen.emit(Path(item.data(0, _PATH)[0]))

    def _menu(self, pos) -> None:
        item = self._recent.itemAt(pos)
        if item is None:
            return
        text, pinned = item.data(0, _PATH)
        path, menu = Path(text), QMenu(self)
        menu.addAction(icon("folder-open"), self.tr("Öffnen")).triggered.connect(
            lambda: self.file_chosen.emit(path)
        )
        menu.addAction(self.tr("Ordner zeigen")).triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        )
        menu.addSeparator()
        menu.addAction(
            icon("pin-off" if pinned else "pin"),
            self.tr("Lösen") if pinned else self.tr("Oben anheften"),
        ).triggered.connect(lambda: self.pin.emit(path, not pinned))
        menu.addAction(icon("x"), self.tr("Aus der Liste entfernen")).triggered.connect(
            lambda: self.forget.emit(path)
        )
        menu.exec(self._recent.viewport().mapToGlobal(pos))
        menu.deleteLater()

    # ------------------------------------------------------------ looks
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_tiles()
        self._zone.setVisible(event.size().height() > 560)  # dropping works everywhere anyway

    def set_drop_active(self, active: bool) -> None:
        self._zone.setProperty("active", "true" if active else "false")
        self._zone.style().polish(self._zone)

    def refresh_icons(self) -> None:
        self._picture.setPixmap(
            icon("file-up", "accent").pixmap(QSize(36, 36), self.devicePixelRatioF())
        )
