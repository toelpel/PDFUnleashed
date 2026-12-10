"""Continuous page viewport: tiled asynchronous rendering, zoom, selection and panning.

The UI thread only paints pixmaps it already has. Missing tiles are requested from the worker;
answers for an outdated scale are dropped.
"""

from __future__ import annotations

import bisect
import math
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractScrollArea

from pdfstudio.domain.geometry import Matrix, zoom_to_scale
from pdfstudio.domain.text_selection import PageText
from pdfstudio.infrastructure.worker.client import WorkerClient

from . import theme

TILE = 1024  # device pixels
GAP = theme.SPACE_L
MIN_ZOOM, MAX_ZOOM = 0.1, 4.0
ZOOM_STEPS = (0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4)
CACHE_BYTES = 256 * 2**20
PREVIEW_WIDTH = 240


@dataclass(slots=True)
class PageItem:
    id: str
    width: float  # display space, points
    height: float
    to_display: Matrix  # page space -> display space
    top: float = 0.0  # canvas coordinates, logical pixels
    rotation: int = 0
    text: PageText | None = None
    links: list[dict] | None = None


class TileCache:
    """LRU of pixmaps, bounded by bytes."""

    def __init__(self, limit: int = CACHE_BYTES):
        self._items: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._limit, self.bytes = limit, 0

    def get(self, key: tuple) -> QPixmap | None:
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        return None

    def put(self, key: tuple, pixmap: QPixmap) -> None:
        if key in self._items:
            self.bytes -= self._size(self._items.pop(key))
        self._items[key] = pixmap
        self.bytes += self._size(pixmap)
        while self.bytes > self._limit and len(self._items) > 1:
            _, old = self._items.popitem(last=False)
            self.bytes -= self._size(old)

    def keep(self, pages: set) -> None:
        """Forget all pixmaps except those of the given pages (first element of the key)."""
        for key in [k for k in self._items if k[0] not in pages]:
            self.bytes -= self._size(self._items.pop(key))

    def clear(self) -> None:
        self._items.clear()
        self.bytes = 0

    @staticmethod
    def _size(p: QPixmap) -> int:
        return p.width() * p.height() * 4


class PageCanvas(QAbstractScrollArea):
    zoom_changed = Signal(float)
    page_changed = Signal(int)
    selection_changed = Signal(bool)
    first_rendered = Signal()
    render_failed = Signal(str)
    link_clicked = Signal(dict)

    def __init__(self, worker: WorkerClient, session: str, parent=None):
        super().__init__(parent)
        self._worker, self._session = worker, session
        self._pages: list[PageItem] = []
        self._zoom = 1.0
        self._fit: str | None = "width"
        self._cache = TileCache()
        self._pending: set[tuple] = set()
        self._failed: set[tuple] = set()
        self._current = 0
        self._tool = "select"
        self._anchor: tuple[int, int] | None = None
        self._focus: tuple[int, int] | None = None
        self._dragging = False
        self._pan_from: tuple[QPoint, QPoint] | None = None
        self._rendered_once = False
        self._wheel_rest = 0
        self._continuous = True
        self._hits: dict[int, list[list]] = {}
        self._hit: tuple[int, int] | None = None
        self._pressed: QPointF | None = None
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(self.tr("PDF-Arbeitsfläche"))
        self._request_timer = QTimer(self, singleShot=True, interval=30)
        self._request_timer.timeout.connect(self._request_visible)
        for bar in (self.verticalScrollBar(), self.horizontalScrollBar()):
            bar.valueChanged.connect(self._scrolled)

    # ------------------------------------------------------------ document
    def set_pages(self, infos: list[dict]) -> None:
        """Show these pages. Everything known about pages that stay is kept."""
        old = {p.id: p for p in self._pages}
        here = self._pages[self._current].id if self._pages else None
        offset = self.verticalScrollBar().value() - (
            self._pages[self._current].top if self._pages else 0
        )
        before = [(p.id, p.rotation) for p in self._pages]
        self._pages = []
        for info in infos:
            w, h, rot = info["w"], info["h"], info["rotation"]
            uw, uh = (h, w) if rot % 180 else (w, h)
            page = PageItem(info["id"], w, h, Matrix.rotation(rot, uw, uh), rotation=rot)
            if page.id in old:
                page.text = old[page.id].text  # page space, so rotation does not matter
            self._pages.append(page)
        after = [(p.id, p.rotation) for p in self._pages]
        if after == before:
            return
        ids = [p.id for p in self._pages]
        self._worker.cancel(self._group)
        self._pending.clear()
        self._failed.clear()
        self._cache.keep(set(after))
        n = ids.index(here) if here in ids else min(self._current, max(0, len(ids) - 1))
        self._current = n
        self._relayout()
        self.set_hits({})
        self._select(None, None)
        if before and ids:
            self.verticalScrollBar().setValue(round(self._pages[n].top + offset))
            self._current = -1  # announce it even if the number stayed the same
            self._set_current(n)

    def reset_render(self) -> None:
        """Forget everything rendered and cancel what is queued."""
        self._worker.cancel(self._group)
        self._pending.clear()
        self._failed.clear()
        self._cache.clear()
        for p in self._pages:
            p.text = p.links = None
        self._request_timer.start()

    def release(self) -> None:
        """The document is being closed: ask the worker for nothing any more."""
        self._worker.cancel(self._group)
        self._request_timer.stop()
        self._pages = []
        self._cache.clear()

    @property
    def _group(self) -> str:
        return f"canvas:{self._session}"

    @property
    def page_count(self) -> int:
        return len(self._pages)

    @property
    def current_page(self) -> int:
        return self._current

    def page_size(self, n: int) -> tuple[float, float]:
        return self._pages[n].width, self._pages[n].height

    # ------------------------------------------------------------ zoom
    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, zoom: float, anchor: QPointF | None = None, *, keep_fit=False) -> None:
        """Zoom while the point under ``anchor`` (viewport coordinates) stays put."""
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        if not keep_fit:
            self._fit = None
        if not self._pages or abs(zoom - self._zoom) < 1e-4:
            return
        vp = self.viewport().rect()
        if anchor is None:
            anchor = QPointF(vp.width() / 2, vp.height() / 2)
        at_top = keep_fit and self.verticalScrollBar().value() == 0
        page, px, py = self._viewport_to_display(anchor)
        self._zoom = zoom
        self._worker.cancel(self._group)
        self._pending.clear()
        self._relayout(refit=False)
        r, s = self._page_rect(page), zoom_to_scale(zoom)
        h, v = self.horizontalScrollBar(), self.verticalScrollBar()
        h.setValue(round(h.value() + r.x() + px * s - anchor.x()))
        v.setValue(0 if at_top else round(v.value() + r.y() + py * s - anchor.y()))
        self.zoom_changed.emit(self._zoom)

    def step_zoom(self, direction: int, anchor: QPointF | None = None) -> None:
        if direction > 0:
            zoom = next((s for s in ZOOM_STEPS if s > self._zoom + 0.005), MAX_ZOOM)
        else:
            zoom = next((s for s in reversed(ZOOM_STEPS) if s < self._zoom - 0.005), MIN_ZOOM)
        self.set_zoom(zoom, anchor)

    def set_fit(self, mode: str) -> None:
        self._fit = mode
        page = self._current
        self._apply_fit()
        if mode == "page":
            self.go_to_page(page)

    def _apply_fit(self) -> None:
        if not self._fit or not self._pages:
            return
        p, base = self._pages[self._current], zoom_to_scale(1)
        full = self.maximumViewportSize()
        bar = self.verticalScrollBar().sizeHint().width()
        zoom = (full.width() - bar - 2 * GAP) / (p.width * base)
        if self._fit == "page":
            zoom = min(zoom, (full.height() - 2 * GAP) / (p.height * base))
        self.set_zoom(zoom, QPointF(0, 0), keep_fit=True)

    # ------------------------------------------------------------ layout
    def _relayout(self, refit: bool = True) -> None:
        s = zoom_to_scale(self._zoom)
        y = float(GAP)
        for n, p in enumerate(self._pages):
            p.top = y if self._continuous or n == self._current else math.inf
            if p.top == y:
                y += p.height * s + GAP
        vp = self.viewport().size()
        v, h = self.verticalScrollBar(), self.horizontalScrollBar()
        v.setRange(0, max(0, math.ceil(y - vp.height())))
        v.setPageStep(vp.height())
        v.setSingleStep(48)
        # 1 px tolerance: rounding must not produce a scroll bar at "fit width".
        overflow = self._content_width() - vp.width()
        h.setRange(0, math.ceil(overflow) if overflow > 1 else 0)
        h.setPageStep(vp.width())
        h.setSingleStep(48)
        if refit:
            self._apply_fit()
        self._update_current()
        self._request_timer.start()
        self.viewport().update()

    def _content_width(self) -> float:
        widest = max((p.width for p in self._pages), default=0)
        return widest * zoom_to_scale(self._zoom) + 2 * GAP

    def _page_rect(self, n: int) -> QRectF:
        """Page rectangle in viewport coordinates, origin snapped to whole device pixels."""
        p, s, dpr = self._pages[n], zoom_to_scale(self._zoom), self.devicePixelRatioF()
        w, h = p.width * s, p.height * s
        area = max(self.viewport().width(), self._content_width())
        x = (area - w) / 2 - self.horizontalScrollBar().value()
        y = p.top - self.verticalScrollBar().value()
        return QRectF(round(x * dpr) / dpr, round(y * dpr) / dpr, w, h)

    def _visible(self) -> range:
        if not self._continuous:
            return range(self._current, min(self._current + 1, len(self._pages)))
        top = self.verticalScrollBar().value()
        tops = [p.top for p in self._pages]
        first = max(0, bisect.bisect_right(tops, top) - 1)
        return range(first, bisect.bisect_left(tops, top + self.viewport().height()))

    def _viewport_to_display(self, pos: QPointF) -> tuple[int, float, float]:
        """Nearest page and the position on it in display space (points)."""
        y = pos.y() + self.verticalScrollBar().value()
        n = self._current
        if self._continuous:
            tops = [p.top for p in self._pages]
            n = max(0, bisect.bisect_right(tops, y + GAP / 2) - 1)
        r, s = self._page_rect(n), zoom_to_scale(self._zoom)
        return n, (pos.x() - r.x()) / s, (pos.y() - r.y()) / s

    def go_to_page(self, n: int, y: float = 0.0) -> None:
        """``y`` is a position on the page in display space (points)."""
        if self._pages:
            n = max(0, min(n, len(self._pages) - 1))
            if not self._continuous:
                self._set_current(n)
                self._relayout()
            top = self._pages[n].top - GAP + y * zoom_to_scale(self._zoom)
            self.verticalScrollBar().setValue(round(top))
            self._set_current(n)

    def show_area(self, n: int, rect) -> None:
        """Scroll until a rectangle in page space is visible."""
        p, s = self._pages[n], zoom_to_scale(self._zoom)
        x0, y0, x1, y1 = p.to_display.apply_rect(rect)
        if not self._continuous:
            self.go_to_page(n)
        page, view = self._page_rect(n), self.viewport().rect()
        box = QRectF(page.x() + x0 * s, page.y() + y0 * s, (x1 - x0) * s, (y1 - y0) * s)
        if not QRectF(view).adjusted(0, 40, 0, -40).contains(box):
            v, h = self.verticalScrollBar(), self.horizontalScrollBar()
            v.setValue(round(v.value() + box.y() - view.height() / 3))
            h.setValue(round(h.value() + box.center().x() - view.width() / 2))

    def set_continuous(self, continuous: bool) -> None:
        n, self._continuous = self._current, continuous
        self._relayout()
        self.go_to_page(n)

    def _set_current(self, n: int) -> None:
        if n != self._current:
            self._current = n
            self.page_changed.emit(n)

    def _update_current(self) -> None:
        if not self._pages or not self._continuous:
            return
        n, _, _ = self._viewport_to_display(QPointF(0, self.viewport().height() / 3))
        bar = self.verticalScrollBar()
        if bar.maximum() and bar.value() == bar.maximum():
            n = self._visible()[-1]
        self._set_current(n)

    def _scrolled(self) -> None:
        self._update_current()
        self._request_timer.start()
        self.viewport().update()

    # ------------------------------------------------------------ rendering
    def _device_scale(self) -> float:
        return zoom_to_scale(self._zoom) * self.devicePixelRatioF()

    def _tiles(self, n: int, margin: int = 0):
        """Yield (key, device rect inside the page, logical top-left) of visible tiles."""
        scale, dpr = self._device_scale(), self.devicePixelRatioF()
        page, p = self._page_rect(n), self._pages[n]
        pw, ph = max(1, round(p.width * scale)), max(1, round(p.height * scale))
        view = QRectF(self.viewport().rect()).adjusted(-margin, -margin, margin, margin)
        vis = page.intersected(view)
        if vis.isEmpty():
            return
        x0 = int((vis.left() - page.x()) * dpr) // TILE
        x1 = min(pw - 1, int((vis.right() - page.x()) * dpr)) // TILE
        y0 = int((vis.top() - page.y()) * dpr) // TILE
        y1 = min(ph - 1, int((vis.bottom() - page.y()) * dpr)) // TILE
        for ty in range(y0, y1 + 1):
            for tx in range(x0, x1 + 1):
                x, y = tx * TILE, ty * TILE
                d = QRect(x, y, min(TILE, pw - x), min(TILE, ph - y))
                yield (
                    (self._page_key(n), round(scale, 4), tx, ty),
                    d,
                    QPointF(page.x() + x / dpr, page.y() + y / dpr),
                )

    def _request_visible(self) -> None:
        for n in self._visible():
            p = self._pages[n]
            key = (self._page_key(n), "preview")
            if self._cache.get(key) is None:
                self._request_render(n, key, PREVIEW_WIDTH / p.width, None, 3)
            for key, d, _ in self._tiles(n, margin=200):
                if self._cache.get(key) is None:
                    clip = [d.x(), d.y(), d.x() + d.width(), d.y() + d.height()]
                    self._request_render(n, key, self._device_scale(), clip, 4)
            if (p.text is None or p.links is None) and (n, "text") not in self._pending:
                self._pending.add((n, "text"))
                self._worker.request(
                    "text",
                    {"session": self._session, "page": n},
                    lambda found, _, n=n: self._text_ready(n, found),
                    priority=6,
                    group=self._group,
                )

    def _request_render(self, n, key, scale, clip, priority) -> None:
        if key in self._pending or key in self._failed:
            return
        self._pending.add(key)
        self._worker.request(
            "render",
            {"session": self._session, "page": n, "scale": scale, "clip": clip},
            lambda info, data: self._tile_ready(key, info, data),
            lambda _code, msg: self._tile_failed(key, msg),
            priority=priority,
            group=self._group,
        )

    def _tile_ready(self, key, info, data) -> None:
        self._pending.discard(key)
        img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
        self._cache.put(key, QPixmap.fromImage(img))
        self.viewport().update()
        if not self._rendered_once and key[1] != "preview":
            self._rendered_once = True
            self.first_rendered.emit()

    def _tile_failed(self, key, message) -> None:
        self._pending.discard(key)
        self._failed.add(key)
        self.render_failed.emit(message)

    def _text_ready(self, n: int, found: dict) -> None:
        self._pending.discard((n, "text"))
        if n < len(self._pages):
            self._pages[n].text = PageText(found["lines"])
            self._pages[n].links = found["links"]

    def _page_key(self, n: int) -> tuple[str, int]:
        return self._pages[n].id, self._pages[n].rotation

    def paintEvent(self, _event) -> None:
        t = theme.tokens()
        painter = QPainter(self.viewport())
        painter.fillRect(self.viewport().rect(), QColor(t.canvas))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        dpr = self.devicePixelRatioF()
        for n in self._visible():
            rect = self._page_rect(n)
            painter.fillRect(rect, Qt.GlobalColor.white)  # page colour is never themed
            if (preview := self._cache.get((self._page_key(n), "preview"))) is not None:
                painter.drawPixmap(rect, preview, QRectF(preview.rect()))
            for key, d, origin in self._tiles(n):
                if (tile := self._cache.get(key)) is not None:
                    size = QSize(d.width(), d.height()).toSizeF() / dpr
                    painter.drawPixmap(QRectF(origin, size), tile, QRectF(tile.rect()))
            self._paint_hits(painter, n, rect)
            self._paint_selection(painter, n, rect)
            painter.setPen(QPen(QColor(t.border), 1))
            painter.drawRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5))

    def _paint_hits(self, painter: QPainter, n: int, rect: QRectF) -> None:
        m = self._pages[n].to_display.then(Matrix.scale(zoom_to_scale(self._zoom)))
        painter.save()
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        for i, hit in enumerate(self._hits.get(n, ())):
            current = self._hit == (n, i)
            colour = QColor(theme.HIT_CURRENT if current else theme.HIT)
            for r in hit:
                x0, y0, x1, y1 = m.apply_rect(r)
                box = QRectF(rect.x() + x0, rect.y() + y0, x1 - x0, y1 - y0)
                painter.fillRect(box, colour)
                if current:  # outlined as well: colour is never the only cue
                    painter.setPen(QPen(QColor(theme.LIGHT.warning), 2))
                    painter.drawRect(box.adjusted(-1, -1, 1, 1))
        painter.restore()

    def set_hits(self, hits: dict[int, list[list]], current: tuple[int, int] | None = None) -> None:
        """Search results per page; ``current`` is (page, number on that page)."""
        self._hits, self._hit = hits, current
        self.viewport().update()

    def _paint_selection(self, painter: QPainter, n: int, rect: QRectF) -> None:
        span = self._span_on(n)
        if not span:
            return
        p = self._pages[n]
        m = p.to_display.then(Matrix.scale(zoom_to_scale(self._zoom)))
        colour = QColor(theme.LIGHT.accent)  # pages stay white in dark mode, so the tint does too
        colour.setAlpha(80)
        path = QPainterPath()  # one path: overlapping line boxes must not tint twice
        path.setFillRule(Qt.FillRule.WindingFill)
        for r in p.text.rects(*span):
            x0, y0, x1, y1 = m.apply_rect(r)
            path.addRect(QRectF(rect.x() + x0, rect.y() + y0, x1 - x0, y1 - y0))
        painter.fillPath(path, colour)

    # ------------------------------------------------------------ selection
    def set_tool(self, tool: str) -> None:
        self._tool = tool
        self._update_cursor(None)

    def _caret(self, pos: QPointF) -> tuple[int, int]:
        n, x, y = self._viewport_to_display(pos)
        p = self._pages[n]
        if p.text is None:
            return n, 0
        return n, p.text.caret_at(*p.to_display.inverted().apply(x, y))

    def _span_on(self, n: int) -> tuple[int, int] | None:
        if not self._anchor or not self._focus or self._pages[n].text is None:
            return None
        (p0, c0), (p1, c1) = sorted((self._anchor, self._focus))
        if not p0 <= n <= p1:
            return None
        start = c0 if n == p0 else 0
        end = c1 if n == p1 else len(self._pages[n].text.chars)
        return (start, end) if end > start else None

    def has_selection(self) -> bool:
        return bool(self._anchor and self._focus and self._anchor != self._focus)

    def selected_text(self) -> str:
        if not self.has_selection():
            return ""
        first, last = sorted((self._anchor[0], self._focus[0]))
        spans = ((n, self._span_on(n)) for n in range(first, last + 1))
        return "\n".join(self._pages[n].text.text(*span) for n, span in spans if span)

    def copy_selection(self) -> None:
        if text := self.selected_text():
            QGuiApplication.clipboard().setText(text)

    def _select(self, anchor, focus) -> None:
        self._anchor, self._focus = anchor, focus
        self.selection_changed.emit(self.has_selection())
        self.viewport().update()

    # ------------------------------------------------------------ input
    def mousePressEvent(self, event) -> None:
        if not self._pages:
            return
        middle = event.button() == Qt.MouseButton.MiddleButton
        left = event.button() == Qt.MouseButton.LeftButton
        if middle or (left and self._tool == "hand"):
            bars = QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self._pan_from = (event.position().toPoint(), bars)
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        elif left:
            caret = self._caret(event.position())
            extend = self._anchor and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            self._dragging = True
            self._pressed = event.position()
            self._select(self._anchor if extend else caret, caret)

    def mouseMoveEvent(self, event) -> None:
        if not self._pages:
            return
        if self._pan_from:
            start, bars = self._pan_from
            delta = event.position().toPoint() - start
            self.horizontalScrollBar().setValue(bars.x() - delta.x())
            self.verticalScrollBar().setValue(bars.y() - delta.y())
        elif self._dragging:
            self._select(self._anchor, self._caret(event.position()))
        else:
            self._update_cursor(event.position())

    def mouseReleaseEvent(self, event) -> None:
        start, self._pressed = self._pressed, None
        self._dragging = False
        self._pan_from = None
        still = start and (start - event.position()).manhattanLength() < 4
        if still and (link := self._link_at(event.position())):
            self.link_clicked.emit(link)
        if self._pages:
            self._update_cursor(event.position())

    def mouseDoubleClickEvent(self, event) -> None:
        if not self._pages or self._tool != "select":
            return
        n, x, y = self._viewport_to_display(event.position())
        p = self._pages[n]
        word = p.text.word_at(*p.to_display.inverted().apply(x, y)) if p.text else None
        if word:
            self._select((n, word[0]), (n, word[1]))

    def _link_at(self, pos: QPointF) -> dict | None:
        n, x, y = self._viewport_to_display(pos)
        p = self._pages[n]
        x, y = p.to_display.inverted().apply(x, y)
        for link in reversed(p.links or ()):
            x0, y0, x1, y1 = link["r"]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return link
        return None

    def _update_cursor(self, pos: QPointF | None) -> None:
        shape = Qt.CursorShape.ArrowCursor
        if self._tool == "hand":
            shape = Qt.CursorShape.OpenHandCursor
        elif pos is not None and self._pages:
            n, x, y = self._viewport_to_display(pos)
            p = self._pages[n]
            if self._link_at(pos):
                shape = Qt.CursorShape.PointingHandCursor
            elif p.text and p.text.hits_text(*p.to_display.inverted().apply(x, y)):
                shape = Qt.CursorShape.IBeamCursor
        self.viewport().setCursor(shape)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel_rest += event.angleDelta().y()  # touchpads send small deltas
            steps = int(self._wheel_rest / 120)
            self._wheel_rest -= steps * 120
            for _ in range(abs(steps)):
                self.step_zoom(1 if steps > 0 else -1, event.position())
            event.accept()
        elif not self._continuous and self._turn_page(event.angleDelta().y()):
            event.accept()
        else:
            super().wheelEvent(event)

    def _turn_page(self, delta: int) -> bool:
        """In single-page view, scrolling past the edge shows the neighbouring page."""
        v = self.verticalScrollBar()
        if delta < 0 and v.value() >= v.maximum() - 1 and self._current < len(self._pages) - 1:
            self.go_to_page(self._current + 1)
            return True
        if delta > 0 and v.value() == 0 and self._current > 0:
            self.go_to_page(self._current - 1)
            v.setValue(v.maximum())
            return True
        return False

    def keyPressEvent(self, event) -> None:
        v, h = self.verticalScrollBar(), self.horizontalScrollBar()
        match event.key():
            case Qt.Key.Key_Escape if self.has_selection():
                self._select(None, None)
            case Qt.Key.Key_PageDown | Qt.Key.Key_Space if self._turn_page(-1):
                pass
            case Qt.Key.Key_PageUp if self._turn_page(1):
                pass
            case Qt.Key.Key_PageDown | Qt.Key.Key_Space:
                v.setValue(v.value() + int(v.pageStep() * 0.9))
            case Qt.Key.Key_PageUp:
                v.setValue(v.value() - int(v.pageStep() * 0.9))
            case Qt.Key.Key_Down:
                v.setValue(v.value() + v.singleStep())
            case Qt.Key.Key_Up:
                v.setValue(v.value() - v.singleStep())
            case Qt.Key.Key_Right:
                h.setValue(h.value() + h.singleStep())
            case Qt.Key.Key_Left:
                h.setValue(h.value() - h.singleStep())
            case Qt.Key.Key_Home:
                v.setValue(0)
            case Qt.Key.Key_End:
                v.setValue(v.maximum())
            case _:
                super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def scrollContentsBy(self, _dx: int, _dy: int) -> None:
        pass  # painted from the scroll positions; see _scrolled
