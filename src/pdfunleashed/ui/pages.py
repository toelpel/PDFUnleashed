"""Page thumbnails with multi-selection and drag & drop: the sidebar and the organiser grid."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QItemSelection,
    QItemSelectionRange,
    QMimeData,
    QModelIndex,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QDrag, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .canvas import TileCache

MIME = "application/x-pdfunleashed-pages"
CACHE_BYTES = 64 * 2**20
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
_LABEL = 24
_PAD = theme.SPACE_S


def _look(page: dict) -> tuple:
    return page["id"], page["rotation"], page.get("rev", 0)


def encode_pages(session: str, pages: list[int]) -> QMimeData:
    mime = QMimeData()
    mime.setData(MIME, json.dumps({"session": session, "pages": pages}).encode())
    return mime


def decode_pages(mime: QMimeData) -> tuple[str, list[int]] | None:
    """Session and pages of our own drag or clipboard data."""
    if not mime.hasFormat(MIME):
        return None
    try:
        data = json.loads(mime.data(MIME).data())
        session, pages = data["session"], data["pages"]
    except ValueError, KeyError, TypeError:
        return None
    if not isinstance(session, str) or not all(type(p) is int for p in pages):
        return None
    return session, pages


class PageModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pages: list[dict] = []

    def set_pages(self, pages: list[dict]) -> None:
        same = [p["id"] for p in pages] == [p["id"] for p in self.pages]
        if same and pages:  # only looks changed: selection and scroll position stay
            self.pages = pages
            self.dataChanged.emit(self.index(0), self.index(len(pages) - 1))
            return
        self.beginResetModel()
        self.pages = pages
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | None = None) -> int:
        return 0 if parent and parent.isValid() else len(self.pages)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return str(index.row() + 1)
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return self.tr("Seite {0} von {1}").format(index.row() + 1, len(self.pages))
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsDragEnabled if index.isValid() else flags


class _Delegate(QStyledItemDelegate):
    def sizeHint(self, _option, _index) -> QSize:
        view: PageList = self.parent()
        width = view.thumb_size + 2 * _PAD
        if not view.grid:  # one centred column
            width = max(width, view.viewport().width() - 2)
        return QSize(width, view.thumb_size + 2 * _PAD + _LABEL)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        view: PageList = self.parent()
        t, row = theme.tokens(), index.row()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        cell = option.rect.adjusted(2, 2, -2, -2)
        if selected or hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.selection if selected else t.hover))
            painter.drawRoundedRect(cell, theme.RADIUS, theme.RADIUS)
        page = view.page_rect(option.rect, row)
        painter.fillRect(page, Qt.GlobalColor.white)
        if pixmap := view.thumbnail(row):
            painter.drawPixmap(page, pixmap)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(t.accent if selected else t.border), 2 if selected else 1))
        painter.drawRect(page)
        label = QRect(cell.x(), cell.bottom() - _LABEL, cell.width(), _LABEL)
        painter.setPen(QColor(t.text if selected else t.text_secondary))
        font = option.font
        font.setBold(selected)
        painter.setFont(font)
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, index.data())
        if focused:
            painter.setPen(QPen(QColor(t.text), 1, Qt.PenStyle.DotLine))
            painter.drawRoundedRect(cell, theme.RADIUS, theme.RADIUS)
        painter.restore()


class PageList(QListView):
    """``activated_page`` on click or Enter; changes are requested, never done here."""

    activated_page = Signal(int)
    selection_changed = Signal()
    move_requested = Signal(list, int)  # pages, before
    pages_dropped = Signal(str, list, int)  # session, pages, before
    files_dropped = Signal(list, int)  # paths, before
    copy_requested = Signal()
    paste_requested = Signal()
    delete_requested = Signal()

    def __init__(self, worker: WorkerClient, session: str, model: PageModel, *, grid: bool):
        super().__init__()
        self._worker, self._session, self.grid = worker, session, grid
        self.thumb_size = 190 if grid else 130
        self._cache = TileCache(CACHE_BYTES)
        self._pending: set[tuple] = set()
        self._failed: set[tuple] = set()
        self._drop_at: int | None = None
        self._lifted: list[int] = []  # pages being dragged within the list
        self._at = QPoint()
        self._scroll = QTimer(self, interval=30)
        self._scroll.timeout.connect(self._scroll_along)
        self.setModel(model)
        self.setItemDelegate(_Delegate(self))
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setSpacing(theme.SPACE_S if grid else 0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)  # ours marks the gap between pages
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setAccessibleName(self.tr("Seitenübersicht") if grid else self.tr("Seiten"))
        self._timer = QTimer(self, singleShot=True, interval=40)
        self._timer.timeout.connect(self._request_visible)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._timer.start())
        self.selectionModel().selectionChanged.connect(lambda *_: self.selection_changed.emit())
        self.clicked.connect(lambda i: self.activated_page.emit(i.row()))
        self.activated.connect(lambda i: self.activated_page.emit(i.row()))

    # ------------------------------------------------------------ pages
    def pages_changed(self) -> None:
        """The model was reset: stale requests and pixmaps go, thumbnails that still fit stay."""
        self.cancel()
        model: PageModel = self.model()
        self._cache.keep({_look(p) for p in model.pages})
        self._failed.clear()
        self._timer.start()

    def cancel(self) -> None:
        self._worker.cancel(self._group)
        self._pending.clear()

    def release(self) -> None:
        """The document is being closed: ask the worker for nothing any more."""
        self.cancel()
        self._timer.stop()
        self.model().set_pages([])
        self._timer.stop()

    def reset_render(self) -> None:
        self._cache.clear()
        self.pages_changed()

    def selected_pages(self) -> list[int]:
        return sorted(i.row() for i in self.selectedIndexes())

    def select_pages(self, pages: list[int]) -> None:
        model = self.selectionModel()
        selection = QItemSelection()  # in one go: every single change would refresh the window
        for n in pages:
            index = self.model().index(n, 0)
            selection.append(QItemSelectionRange(index))
        model.select(selection, model.SelectionFlag.ClearAndSelect)
        if pages:
            first = self.model().index(pages[0], 0)
            model.setCurrentIndex(first, model.SelectionFlag.NoUpdate)
            self.scrollTo(first)

    # ------------------------------------------------------------ thumbnails
    @property
    def _group(self) -> str:
        return f"thumbs:{self._session}:{self.grid}"

    def _scale(self, row: int) -> float:
        page = self.model().pages[row]
        return self.thumb_size / max(page["w"], page["h"])

    def page_rect(self, cell: QRect, row: int) -> QRect:
        page, s = self.model().pages[row], self._scale(row)
        w, h = max(8, round(page["w"] * s)), max(8, round(page["h"] * s))
        x = cell.center().x() - w // 2
        return QRect(x, cell.y() + _PAD + (self.thumb_size - h) // 2, w, h)

    def _key(self, row: int) -> tuple:
        page = self.model().pages[row]
        dpr = round(self.devicePixelRatioF() * 100)
        return _look(page), self.thumb_size, dpr

    def thumbnail(self, row: int) -> QPixmap | None:
        pixmap = self._cache.get(self._key(row))
        if pixmap is None and not self._timer.isActive():
            self._timer.start()
        return pixmap

    def _visible_rows(self) -> list[int]:
        view = self.viewport().rect().adjusted(0, -self.thumb_size, 0, self.thumb_size)
        model = self.model()
        return [
            row
            for row in range(model.rowCount())
            if view.intersects(self.visualRect(model.index(row, 0)))
        ]

    def _request_visible(self) -> None:
        if not self.isVisible():
            return
        wanted = {self._key(row): row for row in self._visible_rows()}
        if self._pending - wanted.keys():  # scrolled on: do not render what nobody sees
            self.cancel()
        for key, row in wanted.items():
            if key in self._pending or key in self._failed or self._cache.get(key) is not None:
                continue
            self._pending.add(key)
            self._worker.request(
                "render",
                {
                    "session": self._session,
                    "page": row,
                    "scale": self._scale(row) * self.devicePixelRatioF(),
                    "once": True,
                },
                lambda info, data, key=key: self._ready(key, info, data),
                lambda _code, _msg, key=key: self._drop(key),
                priority=7,
                group=self._group,
            )

    def _ready(self, key: tuple, info: dict, data) -> None:
        self._pending.discard(key)
        img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
        self._cache.put(key, QPixmap.fromImage(img))
        self.viewport().update()

    def _drop(self, key: tuple) -> None:
        self._pending.discard(key)
        self._failed.add(key)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def resizeEvent(self, event) -> None:
        if not self.grid:
            self.scheduleDelayedItemsLayout()
        super().resizeEvent(event)
        self._timer.start()

    # ------------------------------------------------------------ keyboard
    def event(self, event) -> bool:
        if event.type() == event.Type.ShortcutOverride and (
            event.matches(QKeySequence.StandardKey.Copy)
            or event.matches(QKeySequence.StandardKey.Paste)
            or event.matches(QKeySequence.StandardKey.Delete)
        ):
            event.accept()  # ours while the page list has the focus
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if self._lifted and event.key() == Qt.Key.Key_Escape:
            self._lower()
        elif event.matches(QKeySequence.StandardKey.Copy):
            self.copy_requested.emit()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste_requested.emit()
        elif event.key() == Qt.Key.Key_Delete:
            self.delete_requested.emit()
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------ drag & drop
    # Within the list we drag by ourselves: the pages visibly come along. Only when they leave it,
    # for another tab or window, the system's drag and drop takes over.
    def startDrag(self, _actions) -> None:
        self._lifted = self.selected_pages()
        if self._lifted:
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            self._scroll.start()

    def _lower(self) -> tuple[list[int], int | None]:
        """End the drag: what was lifted, and where it would land."""
        found = self._lifted, self._drop_at
        self._lifted, self._drop_at = [], None
        self._scroll.stop()
        self.viewport().unsetCursor()
        self.viewport().update()
        return found

    def mouseMoveEvent(self, event) -> None:
        if not self._lifted:
            super().mouseMoveEvent(event)
            if self._lifted:
                self._drag_to(event.position().toPoint())
            elif self.grid and not event.buttons():
                over = self.indexAt(event.position().toPoint()).isValid()
                shapes = Qt.CursorShape
                self.viewport().setCursor(shapes.OpenHandCursor if over else shapes.ArrowCursor)
            return
        pos = event.position().toPoint()
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self._lower()
        elif self.viewport().rect().adjusted(-24, -24, 24, 24).contains(pos):
            self._drag_to(pos)
        else:
            pages, _ = self._lower()
            self._drag_out(pages)

    def _drag_to(self, pos: QPoint) -> None:
        self._at, self._drop_at = pos, self.drop_position(pos)
        self.viewport().update()

    def _scroll_along(self) -> None:
        bar, height = self.verticalScrollBar(), self.viewport().height()
        before = bar.value()
        if self._at.y() < 40:
            bar.setValue(before - 16)
        elif self._at.y() > height - 40:
            bar.setValue(before + 16)
        if bar.value() != before:
            self._drag_to(self._at)

    def mouseReleaseEvent(self, event) -> None:
        if not self._lifted:
            super().mouseReleaseEvent(event)
            return
        pages, at = self._lower()
        together = pages[-1] - pages[0] + 1 == len(pages)
        if at is not None and not (together and pages[0] <= at <= pages[-1] + 1):  # else: no move
            self.move_requested.emit(pages, at)

    def shift_pages(self, step: int) -> None:
        """Move the chosen pages one place towards the front or the back."""
        pages = self.selected_pages()
        if pages and step < 0 and pages[0] > 0:
            self.move_requested.emit(pages, pages[0] - 1)
        elif pages and step > 0 and pages[-1] < self.model().rowCount() - 1:
            self.move_requested.emit(pages, pages[-1] + 2)

    def _drag_out(self, pages: list[int]) -> None:
        drag = QDrag(self)
        drag.setMimeData(encode_pages(self._session, pages))
        drag.setPixmap(self._drag_picture(pages))
        drag.setHotSpot(QPoint(-8, -8))
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, Qt.DropAction.MoveAction)

    def _drag_picture(self, pages: list[int]) -> QPixmap:
        t, dpr = theme.tokens(), self.devicePixelRatioF()
        text = self.tr("{0} Seiten").format(len(pages)) if len(pages) > 1 else ""
        text = text or self.tr("Seite {0}").format(pages[0] + 1)
        size = QSize(self.fontMetrics().horizontalAdvance(text) + 24, 30)
        picture = QPixmap(size * dpr)
        picture.setDevicePixelRatio(dpr)
        picture.fill(Qt.GlobalColor.transparent)
        p = QPainter(picture)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(t.accent))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRect(QPoint(), size), theme.RADIUS, theme.RADIUS)
        p.setPen(QColor(t.on_accent))
        p.drawText(QRect(QPoint(), size), Qt.AlignmentFlag.AlignCenter, text)
        p.end()
        return picture

    @staticmethod
    def _files(mime: QMimeData) -> list[Path]:
        paths = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
        return [p for p in paths if p.suffix.lower() in IMAGE_SUFFIXES | {".pdf"}]

    def drop_position(self, pos: QPoint) -> int:
        """The page in front of which something dropped at ``pos`` would land."""
        count = self.model().rowCount()
        for row in range(count):
            r = self.visualRect(self.model().index(row, 0))
            if self._one_column():
                if pos.y() < r.center().y():
                    return row
            elif pos.y() < r.top() or (pos.y() <= r.bottom() and pos.x() < r.center().x()):
                return row
        return count

    def _one_column(self) -> bool:
        model = self.model()
        if model.rowCount() < 2:
            return not self.grid
        a, b = (self.visualRect(model.index(i, 0)) for i in (0, 1))
        return b.top() > a.center().y()

    def dragEnterEvent(self, event) -> None:
        if decode_pages(event.mimeData()) or self._files(event.mimeData()):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        pages = decode_pages(event.mimeData())
        if not pages and not self._files(event.mimeData()):
            event.ignore()
            return
        own = pages and pages[0] == self._session
        event.setDropAction(Qt.DropAction.MoveAction if own else Qt.DropAction.CopyAction)
        event.accept()
        pos = event.position().toPoint()
        self._drop_at = self.drop_position(pos)
        margin, bar = 32, self.verticalScrollBar()
        if pos.y() < margin:
            bar.setValue(bar.value() - 24)
        elif pos.y() > self.viewport().height() - margin:
            bar.setValue(bar.value() + 24)
        self.viewport().update()

    def dragLeaveEvent(self, _event) -> None:
        self._drop_at = None
        self.viewport().update()

    def dropEvent(self, event) -> None:
        at = self.drop_position(event.position().toPoint())
        self._drop_at = None
        self.viewport().update()
        if found := decode_pages(event.mimeData()):
            session, pages = found
            event.accept()
            if session == self._session:
                self.move_requested.emit(pages, at)
            else:
                self.pages_dropped.emit(session, pages, at)
        elif files := self._files(event.mimeData()):
            event.acceptProposedAction()
            self.files_dropped.emit(files, at)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._drop_at is None or not self.model().rowCount():
            return
        last = self._drop_at >= self.model().rowCount()
        row = self._drop_at - 1 if last else self._drop_at
        r = self.visualRect(self.model().index(row, 0))
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for n in self._lifted:  # where they come from
            faded = QColor(theme.tokens().app_bg)
            faded.setAlpha(170)
            painter.fillRect(self.visualRect(self.model().index(n, 0)), faded)
        painter.setPen(QPen(QColor(theme.tokens().accent), 4))
        if self._one_column():
            y = r.bottom() + 1 if last else r.top()
            painter.drawLine(r.left() + 4, y, r.right() - 4, y)
        else:
            gap = self.spacing() // 2 + 1
            x = r.right() + gap if last else r.left() - gap
            x = max(2, min(x, self.viewport().width() - 3))
            painter.drawLine(x, r.top() + 4, x, r.bottom() - 4)
        if self._lifted:
            self._paint_lifted(painter)
        painter.end()

    def _paint_lifted(self, painter: QPainter) -> None:
        """The pages under the mouse, as a small pile."""
        t, n = theme.tokens(), self._lifted[0]
        shape = self.page_rect(QRect(0, 0, self.thumb_size, self.thumb_size), n)
        page = QRect(QPoint(), shape.size() * 0.6)
        page.moveCenter(self._at)
        painter.setOpacity(0.9)
        painter.setPen(QPen(QColor(t.accent), 2))
        for k in range(min(2, len(self._lifted) - 1), -1, -1):
            sheet = page.translated(5 * k, 5 * k)
            painter.fillRect(sheet, Qt.GlobalColor.white)
            if k == 0 and (pixmap := self.thumbnail(n)):
                painter.drawPixmap(sheet, pixmap)
            painter.drawRect(sheet)
        painter.setOpacity(1)
        if len(self._lifted) > 1:
            badge = QRect(page.right() - 12, page.top() - 12, 28, 24)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawRoundedRect(badge, 12, 12)
            painter.setPen(QColor(t.on_accent))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(len(self._lifted)))
