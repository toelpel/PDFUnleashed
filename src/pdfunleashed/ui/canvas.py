"""Continuous page viewport: tiled asynchronous rendering, zoom, selection and panning.

The UI thread only paints pixmaps it already has. Missing tiles are requested from the worker;
answers for an outdated scale are dropped.
"""

from __future__ import annotations

import bisect
import math
from collections import OrderedDict
from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractScrollArea

from pdfunleashed.domain.geometry import Matrix, zoom_to_scale
from pdfunleashed.domain.text_selection import PageText
from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .edit_layer import EditLayer
from .form_design import FormDesigner
from .link_peek import LinkPeek
from .measure import MeasureLayer

TILE = 1024  # device pixels
GAP = theme.SPACE_L
FOLD = 2  # between two pages side by side
MIN_ZOOM, MAX_ZOOM = 0.1, 4.0
ZOOM_STEPS = (0.1, 0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4)
SCAN_SHARE = 0.6  # a picture covering more of the page than this is the page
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
    annots: list[dict] | None = None
    fields: list[dict] | None = None
    pictures: list[list[float]] = field(default_factory=list)  # page space
    rev: int = 0  # changes whenever the page looks different
    stale: tuple | None = None  # key of the previous look, shown until the new one is rendered

    @property
    def key(self) -> tuple[str, int, int]:
        return self.id, self.rotation, self.rev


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
    travel = Signal(int)  # mouse buttons for back (-1) and forward (1)
    text_selected = Signal(bool)  # the user has finished selecting text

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
        self._spread = ""  # "pair": two pages side by side; "book": the first one alone
        self._colours = "normal"
        self.presenting = False
        self._hits: dict[int, list[list]] = {}
        self._spoken: tuple[int, int, int] | None = None
        self._hit: tuple[int, int] | None = None
        self._pressed: QPointF | None = None
        self._lifted: tuple[tuple, QPixmap] | None = None
        self.layer = EditLayer(self, worker, session)
        self.measure = MeasureLayer(self)
        self.design = FormDesigner(self)
        self.blank_mode = False  # offer the empty places of forms without fields
        self.peek = LinkPeek(self, worker, session)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(self.tr("PDF-Arbeitsfläche"))
        self._flash: tuple[int, tuple] | None = None
        self._flash_timer = QTimer(self, singleShot=True, interval=1600)
        self._flash_timer.timeout.connect(self._unflash)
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
        before = [p.key for p in self._pages]
        self._pages = []
        for info in infos:
            w, h, rot = info["w"], info["h"], info["rotation"]
            uw, uh = (h, w) if rot % 180 else (w, h)
            page = PageItem(info["id"], w, h, Matrix.rotation(rot, uw, uh), rotation=rot)
            page.rev = info.get("rev", 0)
            if was := old.get(page.id):
                page.fields = was.fields
                if was.rev == page.rev:
                    page.pictures = was.pictures
                    page.text = was.text  # page space, so rotation does not matter
                elif was.rotation == rot and (was.width, was.height) == (w, h):
                    shown = self._cache.get((was.key, "preview")) is not None
                    page.stale = was.key if shown else was.stale
            self._pages.append(page)
        after = [p.key for p in self._pages]
        if after == before:
            return
        self._spoken = None
        ids = [p.id for p in self._pages]
        self._worker.cancel(self._group)
        self._pending.clear()
        self._failed.clear()
        self._cache.keep({*after, *(p.stale for p in self._pages)})
        n = ids.index(here) if here in ids else min(self._current, max(0, len(ids) - 1))
        self._current = n
        self._relayout()
        self.set_hits({})
        self._select(None, None)
        if before and ids:
            self.verticalScrollBar().setValue(round(self._pages[n].top + offset))
            self._current = -1  # announce it even if the number stayed the same
            self._set_current(n)
        self.layer.pages_changed()
        self.measure.forget()

    def set_blank_mode(self, on: bool) -> None:
        """Read the pages again, with or without the empty places to fill in."""
        if on == self.blank_mode:
            return
        self.blank_mode = on
        for p in self._pages:
            p.fields = p.annots = None
        self._request_timer.start()
        self.viewport().update()

    def forget_fields(self) -> None:
        """Read the form fields again: fields were made or taken away."""
        for p in self._pages:
            p.fields = None
        self._request_timer.start()
        self.viewport().update()

    def reset_render(self) -> None:
        """Forget everything rendered and cancel what is queued."""
        self._worker.cancel(self._group)
        self._pending.clear()
        self._failed.clear()
        self._cache.clear()
        for p in self._pages:
            p.text = p.links = p.annots = p.fields = p.stale = None
        self.layer.reset()
        self._request_timer.start()

    def release(self) -> None:
        """The document is being closed: ask the worker for nothing any more."""
        self.layer.release()
        self.peek.forget()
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

    def annots(self, n: int) -> list[dict]:
        return self._pages[n].annots or []

    def fields(self, n: int) -> list[dict] | None:
        """The form fields of a page; None while not known."""
        return self._pages[n].fields

    def field_at(self, pos: QPointF) -> tuple[int, dict] | None:
        n, x, y = self._viewport_to_display(pos)
        x, y = self._pages[n].to_display.inverted().apply(x, y)
        for f in reversed(self._pages[n].fields or ()):
            x0, y0, x1, y1 = f["rect"]
            if x0 <= x <= x1 and y0 <= y <= y1 and not f["locked"]:
                return n, f
        return None

    def page_key(self, n: int) -> tuple[str, int, int]:
        return self._pages[n].key

    def visible_pages(self) -> range:
        return self._visible()

    def page_rect(self, n: int) -> QRectF:
        return self._page_rect(n)

    def pictures(self, n: int) -> list[list[float]]:
        """Where the page shows pictures, in page space."""
        return self._pages[n].pictures

    def page_matrix(self, n: int) -> Matrix:
        """Page space -> viewport."""
        r = self._page_rect(n)
        place = Matrix.scale(zoom_to_scale(self._zoom)).then(Matrix(e=r.x(), f=r.y()))
        return self._pages[n].to_display.then(place)

    def to_display(self, n: int) -> Matrix:
        """Page space -> display space, in points."""
        return self._pages[n].to_display

    def page_at(self, pos: QPointF) -> int | None:
        """The page under a point, None beside the pages."""
        return next((n for n in self._visible() if self._page_rect(n).contains(pos)), None)

    # ------------------------------------------------------------ zoom
    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def fit(self) -> str | None:
        """ "width" or "page" while the zoom follows the window; None for a zoom of its own."""
        return self._fit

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
        self.layer.place_editor()
        self.layer.drop_ghosts()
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
        base = zoom_to_scale(1)
        full = self.maximumViewportSize()
        bar = self.verticalScrollBar().sizeHint().width()
        wide, high = self._row_size(self._current)
        edge, fold = (0 if self.presenting else 2 * GAP), (FOLD if self._spread else 0)
        bar = 0 if self.presenting else bar
        zoom = (full.width() - bar - edge - fold) / (wide * base)
        if self._fit == "page":
            zoom = min(zoom, (full.height() - edge) / (high * base))
        self.set_zoom(zoom, QPointF(0, 0), keep_fit=True)

    # ------------------------------------------------------------ layout
    def _relayout(self, refit: bool = True) -> None:
        s = zoom_to_scale(self._zoom)
        y = edge = 0.0 if self.presenting else float(GAP)
        n = 0
        while n < len(self._pages):
            row = self.row(n)
            shown = self._continuous or self._current in row
            for i in row:
                self._pages[i].top = y if shown else math.inf
            if shown:
                y += max(self._pages[i].height for i in row) * s + edge
            n = row.stop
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
        widest = max((self._row_size(n)[0] for n in range(len(self._pages))), default=0)
        edge = 0 if self.presenting else 2 * GAP
        return widest * zoom_to_scale(self._zoom) + edge + (FOLD if self._spread else 0)

    # Two pages side by side make a row.
    def _side(self, n: int) -> int:
        """0: left or alone, 1: right."""
        return (n + (self._spread == "book")) % 2 if self._spread else 0

    def row(self, n: int) -> range:
        """The pages shown beside each other."""
        if not self._spread:
            return range(n, n + 1)
        first = n - self._side(n)
        return range(max(0, first), min(first + 2, len(self._pages)))

    def _row_size(self, n: int) -> tuple[float, float]:
        """In points; a page without a neighbour leaves its place empty."""
        pages = [self._pages[i] for i in self.row(n)]
        width = sum(p.width for p in pages)
        if self._spread and len(pages) == 1:
            width *= 2
        return width, max(p.height for p in pages)

    def neighbour(self, n: int, step: int) -> int:
        """The page to show next."""
        row = self.row(n)
        return row.stop if step > 0 else max(0, row.start - 1)

    def set_spread(self, spread: str) -> None:
        if spread != self._spread:
            n, self._spread = self._current, spread
            self._relayout()
            self.go_to_page(n)

    def set_colours(self, colours: str) -> None:
        """How pages look on the screen; the document stays as it is."""
        self._colours = colours
        self.viewport().update()

    def _page_rect(self, n: int) -> QRectF:
        """Page rectangle in viewport coordinates, origin snapped to whole device pixels."""
        p, s, dpr = self._pages[n], zoom_to_scale(self._zoom), self.devicePixelRatioF()
        w, h = p.width * s, p.height * s
        area = max(self.viewport().width(), self._content_width())
        x = (area - w) / 2
        if self._spread:
            x = (area - self._row_size(n)[0] * s - FOLD) / 2
            if self._side(n):
                x += self._pages[max(0, n - 1)].width * s + FOLD
        x -= self.horizontalScrollBar().value()
        y = p.top - self.verticalScrollBar().value()
        return QRectF(round(x * dpr) / dpr, round(y * dpr) / dpr, w, h)

    def _visible(self) -> range:
        if not self._continuous:
            return self.row(self._current) if self._pages else range(0)
        top = self.verticalScrollBar().value()
        tops = [p.top for p in self._pages]
        first = max(0, bisect.bisect_right(tops, top) - 1)
        first = self.row(first).start if self._pages else 0
        return range(first, bisect.bisect_left(tops, top + self.viewport().height()))

    def _viewport_to_display(self, pos: QPointF) -> tuple[int, float, float]:
        """Nearest page and the position on it in display space (points)."""
        y = pos.y() + self.verticalScrollBar().value()
        n = self._current
        if self._continuous:
            tops = [p.top for p in self._pages]
            n = max(0, bisect.bisect_right(tops, y + GAP / 2) - 1)
        if self._spread:
            row = self.row(n)
            n = row.start
            if len(row) > 1 and pos.x() >= self._page_rect(n + 1).x():
                n += 1
        r, s = self._page_rect(n), zoom_to_scale(self._zoom)
        return n, (pos.x() - r.x()) / s, (pos.y() - r.y()) / s

    def go_to_page(self, n: int, y: float = 0.0) -> None:
        """``y`` is a position on the page in display space (points)."""
        if self._pages:
            n = max(0, min(n, len(self._pages) - 1))
            if not self._continuous:
                self._set_current(n)
                self._relayout()
            top = (
                self._pages[n].top - (0 if self.presenting else GAP) + y * zoom_to_scale(self._zoom)
            )
            self.verticalScrollBar().setValue(round(top))
            self._set_current(n)

    def top_position(self) -> tuple[int, float]:
        """The page at the top edge and how far down it is shown, in display space (points)."""
        n, _, y = self._viewport_to_display(QPointF(self.viewport().width() / 4, GAP))
        return n, max(0.0, y)

    def place(self) -> tuple[str, float]:
        """What is at the top right now, for ``go_to_place``."""
        n, y = self.top_position()
        return self._pages[n].id, y

    def go_to_place(self, place: tuple[str, float]) -> bool:
        for n, p in enumerate(self._pages):
            if p.id == place[0]:
                self.go_to_page(n, place[1])
                return True
        return False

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

    def flash(self, n: int, rect) -> None:
        """Show for a moment what is meant."""
        self._flash = (n, tuple(rect))
        self._flash_timer.start()
        self.viewport().update()

    def _unflash(self) -> None:
        self._flash = None
        self.viewport().update()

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
        self.layer.place_editor()
        self.layer.drop_ghosts()
        self.layer.clear_preview()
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
                    (self._pages[n].key, round(scale, 4), tx, ty),
                    d,
                    QPointF(page.x() + x / dpr, page.y() + y / dpr),
                )

    def _request_visible(self) -> None:
        if self.layer.active:
            self.layer.refresh()
        wanted = set()
        for n in self._visible():
            p = self._pages[n]
            key = (self._pages[n].key, "preview")
            wanted.add(key)
            if self._cache.get(key) is None:
                self._request_render(n, key, PREVIEW_WIDTH / p.width, None, 3)
            for key, d, _ in self._tiles(n, margin=200):
                wanted.add(key)
                if self._cache.get(key) is None:
                    clip = [d.x(), d.y(), d.x() + d.width(), d.y() + d.height()]
                    self._request_render(n, key, self._device_scale(), clip, 4)
            self.read_page(n)
        # Scrolled or zoomed on: on pages that take long to draw, what is in view now must not
        # wait for what was in view before.
        self._pending -= self._worker.cancel_except(self._group, wanted)

    def read_page(self, n: int) -> None:
        """Ask for the text of a page, its links, comments and form fields."""
        p = self._pages[n]
        if None in (p.text, p.links, p.annots) and (n, "text") not in self._pending:
            self._pending.add((n, "text"))
            self._worker.request(
                "text",
                {"session": self._session, "page": n, "blanks": self.blank_mode},
                lambda found, _, n=n, b=self.blank_mode: self._text_ready(n, found, b),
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
            tag=key,
        )

    def _tile_ready(self, key, info, data) -> None:
        self._pending.discard(key)
        img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
        self._cache.put(key, QPixmap.fromImage(img))
        if key[1] != "preview":
            self.layer.page_rendered(key[0])
        self.viewport().update()
        if not self._rendered_once and key[1] != "preview":
            self._rendered_once = True
            self.first_rendered.emit()

    def _tile_failed(self, key, message) -> None:
        self._pending.discard(key)
        self._failed.add(key)
        self.render_failed.emit(message)

    def _text_ready(self, n: int, found: dict, blanks: bool = False) -> None:
        self._pending.discard((n, "text"))
        if blanks != self.blank_mode and n < len(self._pages):
            self.read_page(n)  # asked before the mode changed
            return
        if n < len(self._pages):
            self._pages[n].text = PageText(found["lines"])
            self._pages[n].links = found["links"]
            self._pages[n].annots = found["annots"]
            self._pages[n].fields = found["fields"]
            self._pages[n].pictures = found["pictures"]
            if self._colours == "night":
                self.viewport().update()
            self.layer.fields_ready(n)

    def paintEvent(self, _event) -> None:
        t = theme.tokens()
        painter = QPainter(self.viewport())
        desk = "black" if self.presenting else t.canvas
        painter.fillRect(self.viewport().rect(), QColor(desk))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for n in self._visible():
            rect = self._page_rect(n)
            painter.fillRect(rect, Qt.GlobalColor.white)  # page colour is never themed
            self._paint_page(painter, n, rect)
            self._paint_hits(painter, n, rect)
            self._paint_selection(painter, n, rect)
            self._paint_spoken(painter, n, rect)
            self._tint(painter, n, rect)
            painter.setPen(QPen(QColor(t.border), 1))
            painter.drawRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5))
            self.layer.paint(painter, n, rect)
            self.measure.paint(painter, n)
            if self._tool == "form_fields":
                self.design.paint(painter, n)
            if self._flash and self._flash[0] == n:
                x0, y0, x1, y1 = self.page_matrix(n).apply_rect(self._flash[1])
                painter.setPen(QPen(QColor(theme.LIGHT.accent), 3))
                painter.drawRoundedRect(QRectF(x0 - 4, y0 - 4, x1 - x0 + 8, y1 - y0 + 8), 4, 4)

    def _tint(self, painter: QPainter, n: int, rect: QRectF) -> None:
        if self.layer.active or self._colours == "normal":
            return  # true colours while editing
        mode = QPainter.CompositionMode
        painter.save()
        if self._colours == "sepia":
            painter.setCompositionMode(mode.CompositionMode_Multiply)
            painter.fillRect(rect, QColor(theme.SEPIA))
        else:
            painter.setClipPath(self._without_pictures(n, rect))
            painter.setCompositionMode(mode.CompositionMode_Difference)
            painter.fillRect(rect, Qt.GlobalColor.white)
            painter.setCompositionMode(mode.CompositionMode_Screen)
            painter.fillRect(rect, QColor(theme.NIGHT))
        painter.restore()

    def _without_pictures(self, n: int, rect: QRectF) -> QPainterPath:
        """The page but for its pictures. One that fills the page is a scan: that is text."""
        path, m = QPainterPath(), self.page_matrix(n)
        path.addRect(rect)
        for box in self._pages[n].pictures:
            x0, y0, x1, y1 = m.apply_rect(tuple(box))
            picture = QRectF(x0, y0, x1 - x0, y1 - y0).intersected(rect)
            if picture.width() * picture.height() < SCAN_SHARE * rect.width() * rect.height():
                hole = QPainterPath()
                hole.addRect(picture)
                path = path.subtracted(hole)
        return path

    def _paint_page(self, painter: QPainter, n: int, rect: QRectF) -> None:
        p, dpr = self._pages[n], self.devicePixelRatioF()
        for key in (p.key, p.stale):
            if key and (preview := self._cache.get((key, "preview"))) is not None:
                painter.drawPixmap(rect, preview, QRectF(preview.rect()))
                break
        for key, d, origin in self._tiles(n):
            tile = self._cache.get(key)
            if tile is None and p.stale:
                tile = self._cache.get((p.stale, *key[1:]))
            if tile is not None:
                size = QSize(d.width(), d.height()).toSizeF() / dpr
                painter.drawPixmap(QRectF(origin, size), tile, QRectF(tile.rect()))

    def snapshot(self, area: QRectF) -> QPixmap | None:
        """What is rendered in a part of the viewport, without anything drawn on top."""
        box = area.toAlignedRect().intersected(self.viewport().rect())
        if box.isEmpty():
            return None
        n, dpr = self.page_at(QPointF(box.center())), self.devicePixelRatioF()
        if n is None:
            return None
        key = (box.getRect(), self.page_key(n), self.verticalScrollBar().value())
        if not self._lifted or self._lifted[0] != key:
            pixmap = QPixmap(box.size() * dpr)
            pixmap.setDevicePixelRatio(dpr)
            pixmap.fill(Qt.GlobalColor.white)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.translate(-box.topLeft())
            self._paint_page(painter, n, self._page_rect(n))
            painter.end()
            self._lifted = (key, pixmap)
        return self._lifted[1]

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

    # ------------------------------------------------------------ reading aloud
    def page_text(self, n: int) -> PageText | None:
        return self._pages[n].text

    def reading_start(self) -> tuple[int, int]:
        """Page and character to start at: the selection, else the top of what is visible."""
        if self.has_selection():
            return min(self._anchor, self._focus)
        n, text = self._current, self._pages[self._current].text
        page_id, y = self.place()
        if text and page_id == self._pages[n].id:
            m = self._pages[n].to_display
            for i, c in enumerate(text.chars):
                if m.apply_rect(c.rect)[1] >= y - 2:
                    return n, i
        return n, 0

    def set_spoken(self, word: tuple[int, int, int] | None) -> None:
        """The word being said: page, first and last character."""
        if word == self._spoken:
            return
        self._spoken = word
        if word and (text := self._pages[word[0]].text):
            rects = text.rects(word[1], word[2] + 1)
            if rects:
                self.show_area(word[0], rects[0])
        self.viewport().update()

    def _paint_spoken(self, painter: QPainter, n: int, rect: QRectF) -> None:
        p = self._pages[n]
        if not self._spoken or self._spoken[0] != n or p.text is None:
            return
        m = p.to_display.then(Matrix.scale(zoom_to_scale(self._zoom)))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFE066"))
        for r in p.text.rects(self._spoken[1], self._spoken[2] + 1):
            x0, y0, x1, y1 = m.apply_rect(r)
            box = QRectF(rect.x() + x0 - 2, rect.y() + y0 - 1, x1 - x0 + 4, y1 - y0 + 2)
            painter.drawRoundedRect(box, 3, 3)
        painter.restore()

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
        self.layer.set_tool(tool)
        if tool != "measure":
            self.measure.cancel()  # finished measurements stay; they belong to the page
        if tool != "form_fields":
            self.design.forget()
        if self.layer.active and self.has_selection():
            self._select(None, None)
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

    def selected_areas(self) -> list[tuple[int, list]]:
        """Pages with selected text, and one rectangle per line in page space."""
        if not self.has_selection():
            return []
        first, last = sorted((self._anchor[0], self._focus[0]))
        spans = ((n, self._span_on(n)) for n in range(first, last + 1))
        return [(n, self._pages[n].text.rects(*span)) for n, span in spans if span]

    def selected_text(self) -> str:
        if not self.has_selection():
            return ""
        first, last = sorted((self._anchor[0], self._focus[0]))
        spans = ((n, self._span_on(n)) for n in range(first, last + 1))
        return "\n".join(self._pages[n].text.text(*span) for n, span in spans if span)

    def text_in(self, n: int, box: list[float]) -> str:
        """Text inside a rectangle of a page as it is seen."""
        p = self._pages[n]
        if p.text is None:
            return ""
        x0, y0, x1, y1 = p.to_display.inverted().apply_rect(tuple(box))
        lines: dict[int, str] = {}
        for c in p.text.chars:
            a, b, c_, d = c.rect
            if x0 <= (a + c_) / 2 <= x1 and y0 <= (b + d) / 2 <= y1:
                lines[c.line] = lines.get(c.line, "") + c.text
        return "\n".join(t.strip() for t in lines.values() if t.strip())

    def copy_selection(self) -> None:
        if text := self.selected_text():
            QGuiApplication.clipboard().setText(text)

    def _select(self, anchor, focus) -> None:
        self._anchor, self._focus = anchor, focus
        self.selection_changed.emit(self.has_selection())
        self.viewport().update()

    # ------------------------------------------------------------ input
    def mousePressEvent(self, event) -> None:
        self.peek.forget()
        back = {Qt.MouseButton.BackButton: -1, Qt.MouseButton.ForwardButton: 1}
        if event.button() in back:
            self.travel.emit(back[event.button()])
            return
        if not self._pages:
            return
        if self.presenting:
            self._turn_page(-1 if event.button() == Qt.MouseButton.LeftButton else 1)
            return
        middle = event.button() == Qt.MouseButton.MiddleButton
        left = event.button() == Qt.MouseButton.LeftButton
        if middle or (left and self._tool == "hand"):
            bars = QPoint(self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self._pan_from = (event.position().toPoint(), bars)
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        elif left and self._tool == "measure":
            self.setFocus()
            self.measure.press(event.position(), _shift(event), _alt(event))
        elif left and self._tool == "form_fields":
            self.setFocus()
            self.design.press(event.position())
        elif left and self.layer.active:
            self.setFocus()
            self.layer.press(event)
        elif left:
            self.layer.close_editor(apply=True, force=True)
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
        elif self._tool == "measure":
            self.measure.move(event.position(), _shift(event), _alt(event))
            self._update_cursor(event.position())
        elif self._tool == "form_fields":
            self.design.move(event.position())
            self._update_cursor(event.position())
        elif self.layer.active:
            self.layer.move(event)
        elif not self.presenting:
            self.peek.point_at(self._link_at(event.position()))
            self._update_cursor(event.position())

    def leaveEvent(self, event) -> None:
        self.layer.leave()
        self.peek.forget()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        start, self._pressed = self._pressed, None
        selecting, self._dragging = self._dragging, False
        panned, self._pan_from = self._pan_from, None
        if self._tool == "measure" and not panned:
            if event.button() == Qt.MouseButton.LeftButton:
                self.measure.release(event.position(), _shift(event), _alt(event))
            self._update_cursor(event.position())
            return
        if self._tool == "form_fields" and not panned:
            if event.button() == Qt.MouseButton.LeftButton:
                self.design.release(event.position())
            self._update_cursor(event.position())
            return
        if self.layer.active and not panned:
            if event.button() == Qt.MouseButton.LeftButton:
                self.layer.release_mouse()
            return
        still = start and (start - event.position()).manhattanLength() < 4
        if still and selecting and (field := self.field_at(event.position())):
            self.layer.edit_field(*field)
        elif still and (link := self._link_at(event.position())):
            self.link_clicked.emit(link)
        elif still and selecting and (found := self.layer.annot_at(event.position())):
            self.layer.edit_note(*found)
        elif selecting:
            self.text_selected.emit(self.has_selection())
        if self._pages:
            self._update_cursor(event.position())

    def mouseDoubleClickEvent(self, event) -> None:
        if self._tool == "measure":
            self.measure.finish()
            return
        if self._tool == "form_fields":
            self.design.double_click(event.position())
            return
        if self._pages and self.layer.active:
            self.layer.double_click(event)
        if not self._pages or self._tool != "select":
            return
        n, x, y = self._viewport_to_display(event.position())
        p = self._pages[n]
        word = p.text.word_at(*p.to_display.inverted().apply(x, y)) if p.text else None
        if word:
            self._select((n, word[0]), (n, word[1]))
            self.text_selected.emit(True)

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
        elif self._tool == "measure":
            shape = self.measure.cursor_at(pos) if pos is not None else Qt.CursorShape.CrossCursor
        elif self._tool == "form_fields":
            shape = self.design.cursor_at(pos) if pos is not None else Qt.CursorShape.CrossCursor
        elif pos is not None and self._pages:
            n, x, y = self._viewport_to_display(pos)
            p = self._pages[n]
            field = self.field_at(pos)
            if field and field[1]["kind"] == "text":
                shape = Qt.CursorShape.IBeamCursor
            elif field or self._link_at(pos) or self.layer.annot_at(pos):
                shape = Qt.CursorShape.PointingHandCursor
            elif p.text and p.text.hits_text(*p.to_display.inverted().apply(x, y)):
                shape = Qt.CursorShape.IBeamCursor
        self.viewport().setCursor(shape)

    def contextMenuEvent(self, event) -> None:
        # Sent on from the viewport, so the position is in its coordinates.
        at = QPointF(event.pos())
        if self._tool == "measure" and self._pages and self.measure.menu(at, event.globalPos()):
            return
        if self._tool == "form_fields" and self._pages and self.design.menu(at, event.globalPos()):
            return
        super().contextMenuEvent(event)

    def wheelEvent(self, event) -> None:
        self.peek.forget()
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
        if (
            delta < 0
            and v.value() >= v.maximum() - 1
            and self.row(self._current).stop < len(self._pages)
        ):
            self.go_to_page(self.neighbour(self._current, 1))
            return True
        if delta > 0 and v.value() == 0 and self.row(self._current).start > 0:
            self.go_to_page(self.neighbour(self._current, -1))
            v.setValue(v.maximum())
            return True
        return False

    def keyPressEvent(self, event) -> None:
        if self.layer.active and self._pages and self.layer.key(event):
            return
        if self._tool == "measure" and self.measure.key(event):
            return
        if self._tool == "form_fields" and self._pages and self.design.key(event):
            return
        v, h = self.verticalScrollBar(), self.horizontalScrollBar()
        match event.key():
            case Qt.Key.Key_Escape if self.has_selection():
                self._select(None, None)
            case Qt.Key.Key_Right | Qt.Key.Key_Down if self.presenting:
                self._turn_page(-1)
            case Qt.Key.Key_Left | Qt.Key.Key_Up if self.presenting:
                self._turn_page(1)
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
        self.layer.place_editor()

    def scrollContentsBy(self, _dx: int, _dy: int) -> None:
        pass  # painted from the scroll positions; see _scrolled


def _shift(event) -> bool:
    return bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)


def _alt(event) -> bool:
    """Alt: measure where the mouse is, not on the nearest corner."""
    return bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
