"""Pictures of pages inside dialogs, showing the result before anything is changed."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .components import IconButton, label
from .icons import icon

_PAD = 14


class PageView(QWidget):
    """One page, as it is or as a change would make it look."""

    settled = Signal(bool)  # whether the wanted picture could be made

    def __init__(self, worker: WorkerClient, session: str, pages: list[dict], page: int):
        super().__init__()
        self._worker, self._session, self._pages = worker, session, pages
        self.page = page
        self._change: tuple[str, dict] | None = None
        self._pixmap: QPixmap | None = None
        self._error = ""
        self._group = f"preview:{id(self)}"
        self.setMinimumSize(300, 380)
        self.setAccessibleName(self.tr("Vorschau"))
        self._timer = QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._request)

    def set_page(self, page: int) -> None:
        self.page = page
        self._pixmap = None
        self.refresh()

    def set_change(self, action: str | None, args: dict | None = None) -> None:
        change = (action, args) if action else None
        if change != self._change:
            self._change = change
            self.refresh()

    def refresh(self) -> None:
        self._error = ""
        self._timer.start()
        self.update()

    def release(self) -> None:
        self._timer.stop()
        self._worker.cancel(self._group)

    def page_size(self) -> tuple[float, float]:
        p = self._pages[self.page]
        return p["w"], p["h"]

    def _request(self) -> None:
        self._worker.cancel(self._group)
        area = self.page_rect()
        scale = max(0.05, area.width() * self.devicePixelRatioF() / self.page_size()[0])
        args = {"session": self._session, "page": self.page, "scale": scale}
        op = "render"
        if self._change:
            op, args["action"], args["args"] = "preview", *self._change

        def ready(info: dict, data) -> None:
            img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
            self._pixmap = QPixmap.fromImage(img)
            self.update()
            self.settled.emit(True)

        def failed(_code: str, message: str) -> None:
            self._error = message
            self.update()
            self.settled.emit(False)

        self._worker.request(op, args, ready, failed, priority=2, group=self._group)

    # ------------------------------------------------------------ geometry
    def placement(self) -> tuple[QSizeF, QRectF]:
        """Size of the sheet and where the page lies on it, in points."""
        w, h = self.page_size()
        return QSizeF(w, h), QRectF(0, 0, w, h)

    def _sheet(self) -> tuple[QRectF, float]:
        paper, _ = self.placement()
        room = QRectF(self.rect()).adjusted(_PAD, _PAD, -_PAD, -_PAD)
        s = min(room.width() / paper.width(), room.height() / paper.height())
        size = QSizeF(paper.width() * s, paper.height() * s)
        centre = room.center()
        return QRectF(QPointF(centre.x() - size.width() / 2, centre.y() - size.height() / 2),
                      size), s  # fmt: skip

    def page_rect(self) -> QRectF:
        sheet, s = self._sheet()
        _, r = self.placement()
        return QRectF(sheet.x() + r.x() * s, sheet.y() + r.y() * s, r.width() * s, r.height() * s)

    # ------------------------------------------------------------ painting
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._timer.start()

    def paintEvent(self, _event) -> None:
        t, p = theme.tokens(), QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.canvas))
        p.drawRoundedRect(self.rect(), theme.RADIUS, theme.RADIUS)
        sheet, _ = self._sheet()
        p.fillRect(sheet, Qt.GlobalColor.white)
        p.save()
        p.setClipRect(sheet)
        self.paint_pages(p)
        p.restore()
        p.setPen(QPen(QColor(t.border), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(sheet)
        self.paint_over(p)
        if self._error:
            p.fillRect(sheet, QColor(255, 255, 255, 215))
            p.setPen(QColor(theme.LIGHT.error))
            flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
            p.drawText(sheet.adjusted(12, 12, -12, -12), flags, self._error)

    def caption(self) -> str:
        """What is shown, under the picture."""
        return self.tr("Seite {0}").format(self.page + 1)

    def paint_pages(self, painter: QPainter) -> None:
        if self._pixmap:
            painter.drawPixmap(self.page_rect(), self._pixmap, QRectF(self._pixmap.rect()))

    def paint_over(self, painter: QPainter) -> None:
        """For subclasses."""


class CropView(PageView):
    """A page with a frame that can be pulled; margins are points of the page as seen."""

    margins_changed = Signal()

    def __init__(self, *args):
        super().__init__(*args)
        self.margins = [0.0, 0.0, 0.0, 0.0]
        self._grab: tuple[str, QPointF, list[float]] | None = None
        self.setMouseTracking(True)

    def set_margins(self, margins: list[float]) -> None:
        self.margins = list(margins)
        self.update()

    def frame(self) -> QRectF:
        r, (w, h) = self.page_rect(), self.page_size()
        sx, sy = r.width() / w, r.height() / h
        left, top, right, bottom = self.margins
        return r.adjusted(left * sx, top * sy, -right * sx, -bottom * sy)

    def _handles(self) -> dict[str, QPointF]:
        f = self.frame()
        c = f.center()
        return {
            "lt": f.topLeft(), "rt": f.topRight(), "lb": f.bottomLeft(), "rb": f.bottomRight(),
            "l": QPointF(f.left(), c.y()), "r": QPointF(f.right(), c.y()),
            "t": QPointF(c.x(), f.top()), "b": QPointF(c.x(), f.bottom()),
        }  # fmt: skip

    def _hit(self, pos: QPointF) -> str:
        for name, p in self._handles().items():
            if (p - pos).manhattanLength() < 16:
                return name
        return "move" if self.frame().contains(pos) else ""

    def mousePressEvent(self, event) -> None:
        if name := self._hit(event.position()):
            self._grab = (name, event.position(), list(self.margins))

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if not self._grab:
            shapes = Qt.CursorShape
            self.setCursor({
                "lt": shapes.SizeFDiagCursor, "rb": shapes.SizeFDiagCursor,
                "rt": shapes.SizeBDiagCursor, "lb": shapes.SizeBDiagCursor,
                "l": shapes.SizeHorCursor, "r": shapes.SizeHorCursor, "t": shapes.SizeVerCursor,
                "b": shapes.SizeVerCursor, "move": shapes.SizeAllCursor,
            }.get(self._hit(pos), shapes.ArrowCursor))  # fmt: skip
            return
        name, start, (left, top, right, bottom) = self._grab
        (w, h), r = self.page_size(), self.page_rect()
        dx = (pos.x() - start.x()) * w / r.width()
        dy = (pos.y() - start.y()) * h / r.height()
        least = 30
        if name == "move":
            dx = min(max(dx, -left), right)
            dy = min(max(dy, -top), bottom)
            margins = [left + dx, top + dy, right - dx, bottom - dy]
        else:
            margins = [
                min(max(0.0, left + dx), w - right - least) if "l" in name else left,
                min(max(0.0, top + dy), h - bottom - least) if "t" in name else top,
                min(max(0.0, right - dx), w - left - least) if "r" in name else right,
                min(max(0.0, bottom - dy), h - top - least) if "b" in name else bottom,
            ]
        self.margins = margins
        self.margins_changed.emit()
        self.update()

    def mouseReleaseEvent(self, _event) -> None:
        self._grab = None

    def paint_over(self, painter: QPainter) -> None:
        f, outside = self.frame(), QPainterPath()
        outside.addRect(self.page_rect())
        inside = QPainterPath()
        inside.addRect(f)
        painter.fillPath(outside.subtracted(inside), QColor(0, 0, 0, 110))
        accent = QColor(theme.LIGHT.accent)
        painter.setPen(QPen(accent, 1.5))
        painter.drawRect(f)
        painter.setBrush(Qt.GlobalColor.white)
        for p in self._handles().values():
            painter.drawRoundedRect(QRectF(p.x() - 4, p.y() - 4, 8, 8), 2, 2)


class PreviewPane(QWidget):
    """A page view with buttons to look at other pages."""

    page_changed = Signal(int)

    def __init__(self, view: PageView, pages: list[int]):
        super().__init__()
        self.view, self._list = view, pages
        self._prev = IconButton(icon_=icon("chevron-left"), label=self.tr("Vorherige Seite"))
        self._next = IconButton(icon_=icon("chevron-right"), label=self.tr("Nächste Seite"))
        self._text = label("", "secondary")
        self._prev.clicked.connect(lambda: self._step(-1))
        self._next.clicked.connect(lambda: self._step(1))
        row = QHBoxLayout()
        row.addStretch()
        for w in (self._prev, self._text, self._next):
            row.addWidget(w)
        row.addStretch()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(theme.SPACE_XS)
        box.addWidget(view, 1)
        box.addLayout(row)
        self._sync()

    def set_pages(self, pages: list[int]) -> None:
        """The pages to leaf through; the shown one stays if it is among them."""
        if pages == self._list or not pages:
            return
        self._list = pages
        if self.view.page not in pages:
            self._show(pages[0])
        self._sync()

    def show_page(self, page: int) -> None:
        if page != self.view.page:
            self._show(page)
            self._sync()

    def _show(self, page: int) -> None:
        self.view.set_page(page)
        self.page_changed.emit(page)

    def _step(self, by: int) -> None:
        self._show(self._list[self._list.index(self.view.page) + by])
        self._sync()

    def _sync(self) -> None:
        if self.view.page not in self._list:
            self._list = sorted({*self._list, self.view.page})
        at = self._list.index(self.view.page)
        self._prev.setEnabled(at > 0)
        self._next.setEnabled(at < len(self._list) - 1)
        self._text.setText(self.view.caption())
