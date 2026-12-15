"""Everything the user does *to* a page: select, move, resize, draw, type, comment.

The layer sits on the canvas, which hands it mouse and keyboard while one of its tools is active.
It never changes a document itself: it asks the view, and shows what will happen until the new
page is rendered.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, NamedTuple

from PySide6.QtCore import QDate, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPainterPath, QPen, QPixmap

from pdfunleashed.domain.geometry import Matrix, zoom_to_scale
from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .form_fields import FieldEditor, paint_fields
from .page_editors import BoxEditor, NoteEditor, ParagraphEditor, RunEditor, SectionEditor
from .strokes import distance, line_box, relative, simplify

if TYPE_CHECKING:
    from .canvas import PageCanvas

SHAPES = ("rect", "ellipse", "line", "arrow")
PLACING = ("add_text", "add_image", "sign", "tick", "note", "stamp", "seal")
TOOLS = ("edit", *PLACING, *SHAPES, "ink", "area", "ocr_area", "redact")
HANDLE, GRAB, SNAP = 8, 7, 6  # logical pixels
MIN_BOX = 4.0  # points
SEAL_SIZE = (190.0, 54.0)  # points: the note of a digital signature, when just clicked

DEFAULT_STYLE = {
    "stroke": "#0866d9", "fill": None, "width": 2.0, "opacity": 1.0,
    "color": "#000000", "size": 12.0, "family": "sans", "bold": False, "italic": False,
    "align": "left", "mark": "#ffe066", "stamp": "Genehmigt", "tick": "check",
}  # fmt: skip
STAMPS = {"Genehmigt": "#167a42", "Entwurf": "#526174", "Vertraulich": "#b42318",
          "Bezahlt": "#0866d9", "Kopie": "#526174", "Dringend": "#b42318"}  # fmt: skip
# What «Ankreuzen» draws, in a box of 1 x 1.
TICKS = {"check": [[[0, 0.55], [0.36, 1], [1, 0]]], "cross": [[[0, 0], [1, 1]], [[1, 0], [0, 1]]]}
TICK_SIZE = 10.0  # points
PEN = "#10306e"
SHAPE_STYLE = ("stroke", "fill", "width", "opacity")
TEXT_STYLE = ("color", "size", "family", "bold", "italic", "align", "opacity")
_LISTS = {"object": ("objects", "id"), "image": ("images", "index"), "annot": ("annots", "xref")}


class Ref(NamedTuple):
    page: int
    kind: str  # "object" | "image" (part of the original page) | "annot"
    key: str | int


@dataclass
class _Drag:
    kind: str  # "move" | "resize" | "marquee" | "draw" | "ink"
    page: int
    start: QPointF
    pos: QPointF
    handle: str = ""
    stroke: list[QPointF] = field(default_factory=list)
    moved: bool = False
    run: dict | None = None  # the text under the mouse at the start
    rect: list[float] | None = None  # the paragraph that is moved, in page space
    keep_ratio: bool = True


@dataclass
class _Ghost:
    """What was just done, shown until the changed page arrives."""

    page: int
    key: tuple
    paint: Callable[[QPainter], None]


class EditLayer(QObject):
    edit_requested = Signal(int, str, dict, object)  # page, action, args, what to do then
    selection_changed = Signal()
    tool_finished = Signal()  # a placing tool has done its work
    image_wanted = Signal(object)  # callback that takes a path
    read_wanted = Signal(int, list)  # page, part of it as it is seen: recognise its text
    refused = Signal(str)  # why something cannot be edited
    area_changed = Signal()  # a part of a page was marked, or no longer is
    nothing_to_fill = Signal()  # no field and no empty place in the whole document
    seal_placed = Signal(int, list)  # page, box as the page is seen: for a digital signature

    def __init__(self, canvas: PageCanvas, worker: WorkerClient, session: str):
        super().__init__(canvas)
        self.canvas, self._worker, self._session = canvas, worker, session
        self.tool = "select"
        self.style = dict(DEFAULT_STYLE)
        # Strokes and height / width of the stored signature, or ["image", path, height / width].
        self.signature: list | None = None
        self._from_start = False  # looking for the first field: say so if there is none
        self._wrap = False  # looking for it: the pages before the one shown still to come
        self.selection: list[Ref] = []
        self.editor: BoxEditor | RunEditor | ParagraphEditor | NoteEditor | None = None
        self._contents: dict[tuple, dict] = {}
        self._wanted: set[tuple] = set()
        self._hover: tuple[int, str, object] | None = None
        self._drag: _Drag | None = None
        self._ghosts: list[_Ghost] = []
        self._guides: list[tuple[QPointF, QPointF]] = []
        self._seek: tuple[int, int | None, int] | None = None
        self._preview: tuple[tuple, QRectF, QPixmap] | None = None
        self.area: tuple[int, list[float]] | None = None  # page, rectangle as the page is seen
        self.cropping = False  # the handles of the selected image cut it instead of scaling it
        self._opening = 0  # counts the clicks on text, whose paragraphs are read in the background
        self._nudge = QPointF()
        self._nudge_timer = QTimer(self, singleShot=True, interval=350)
        self._nudge_timer.timeout.connect(self._apply_nudge)

    # ------------------------------------------------------------ state
    @property
    def active(self) -> bool:
        return self.tool in TOOLS

    @property
    def _group(self) -> str:
        return f"edit:{self._session}"

    def set_tool(self, tool: str) -> None:
        if tool == self.tool:
            return
        if self.tool not in PLACING:  # what a placing tool has just opened stays open
            self.close_editor(apply=True, force=True)
        self.tool = tool
        self.set_area(None)
        self._drag = self._hover = None
        self._guides = []
        if tool != "edit":
            self.select([])
        if self.active:
            self.refresh()
        self._repaint()

    def release(self) -> None:
        self._worker.cancel(self._group)
        self._worker.cancel(f"{self._group}:preview")
        self._nudge_timer.stop()
        self._drop_editor()
        self.selection, self._ghosts, self._contents = [], [], {}

    def reset(self) -> None:
        """The worker was restarted."""
        self._drop_editor()
        self._contents.clear()
        self._wanted.clear()
        self._ghosts.clear()
        self._preview = None
        self.select([])

    def pages_changed(self) -> None:
        """The document was changed: forget what no longer fits."""
        keys = {self.canvas.page_key(n) for n in range(self.canvas.page_count)}
        self._contents = {k: v for k, v in self._contents.items() if k in keys}
        self._worker.cancel(self._group)
        self._wanted.clear()
        self._hover = self._drag = None
        self.set_area(None)
        if self.editor and (
            self.editor.page >= self.canvas.page_count
            or self.canvas.page_key(self.editor.page) != self.editor.key
        ):
            if getattr(self.editor, "stays", False) and self._same_page(self.editor):
                self.editor.key = self.canvas.page_key(self.editor.page)
            else:
                self._drop_editor()
        self.selection = [r for r in self.selection if r.page < self.canvas.page_count]
        if self.active:
            self.refresh()

    def _same_page(self, editor) -> bool:
        n = editor.page
        return n < self.canvas.page_count and self.canvas.page_key(n)[:2] == editor.key[:2]

    def page_rendered(self, key: tuple) -> None:
        """The first up-to-date picture of a page arrived: it replaces its ghosts."""
        self._ghosts = [g for g in self._ghosts if g.key[0] != key[0] or g.key == key]

    def drop_ghosts(self) -> None:
        self._ghosts.clear()
        self._repaint()

    def refresh(self) -> None:
        """Ask what is on the visible pages."""
        for n in self.canvas.visible_pages():
            key = self.canvas.page_key(n)
            if key in self._contents or key in self._wanted:
                continue
            self._wanted.add(key)
            self._worker.request(
                "contents",
                {"session": self._session, "page": n},
                lambda found, _, key=key, n=n: self._found(n, key, found),
                lambda _code, _msg, key=key: self._wanted.discard(key),
                priority=4,
                group=self._group,
            )

    def _found(self, n: int, key: tuple, found: dict) -> None:
        self._wanted.discard(key)
        self._contents[key] = found
        self.selection = [r for r in self.selection if r.page != n or self._data(r) is not None]
        self.selection_changed.emit()
        self._repaint()

    def contents(self, n: int) -> dict | None:
        return self._contents.get(self.canvas.page_key(n))

    def _repaint(self) -> None:
        self.canvas.viewport().update()

    # ------------------------------------------------------------ selection
    def set_area(self, area: tuple[int, list[float]] | None) -> None:
        if area != self.area:
            self.area = area
            self.area_changed.emit()
            self._repaint()

    def set_cropping(self, on: bool) -> None:
        if on != self.cropping:
            self.cropping = on
            self.selection_changed.emit()
            self._repaint()

    def area_rect(self) -> QRectF:
        """The marked area in viewport coordinates."""
        n, (x0, y0, x1, y1) = self.area
        r, s = self.canvas.page_rect(n), zoom_to_scale(self.canvas.zoom)
        return QRectF(r.x() + x0 * s, r.y() + y0 * s, (x1 - x0) * s, (y1 - y0) * s)

    def select(self, refs: list[Ref]) -> None:
        if refs != self.selection:
            self.cropping = False
            self.selection = refs
            self.selection_changed.emit()
            self._repaint()

    def _data(self, ref: Ref) -> dict | None:
        found = self.contents(ref.page) if ref.page < self.canvas.page_count else None
        if found is None:
            return None
        name, key = _LISTS[ref.kind]
        return next((d for d in found[name] if d[key] == ref.key), None)

    def selected(self) -> list[tuple[Ref, dict]]:
        return [(r, d) for r in self.selection if (d := self._data(r)) is not None]

    def selected_kinds(self) -> set[str]:
        """What is selected: object types, "picture" for images of the page, "annot"."""
        names = {"image": "picture", "annot": "annot"}
        return {names.get(r.kind) or d["type"] for r, d in self.selected()}

    # ------------------------------------------------------------ geometry
    def _m(self, n: int) -> Matrix:
        return self.canvas.page_matrix(n)

    def _quad(self, ref: Ref, data: dict) -> QRectF:
        """Bounding rectangle in viewport coordinates."""
        x0, y0, x1, y1 = self._m(ref.page).apply_rect(tuple(data["rect"]))
        return QRectF(x0, y0, x1 - x0, y1 - y0)

    def _to_page(self, n: int, p: QPointF) -> QPointF:
        return QPointF(*self._m(n).inverted().apply(p.x(), p.y()))

    def _to_display(self, n: int, p: QPointF) -> QPointF:
        """Points on the page as it is seen, i.e. the frame of new objects."""
        r, s = self.canvas.page_rect(n), zoom_to_scale(self.canvas.zoom)
        return QPointF((p.x() - r.x()) / s, (p.y() - r.y()) / s)

    def _frame(self, n: int, obj: dict) -> Matrix:
        """Frame of an object -> viewport."""
        return Matrix(*obj["frame"]).then(self._m(n))

    def _points(self, n: int, obj: dict) -> list[list[QPointF]]:
        """The strokes of an object in viewport coordinates."""
        m, (x0, y0, x1, y1) = self._frame(n, obj), obj["box"]
        return [
            [QPointF(*m.apply(x0 + px * (x1 - x0), y0 + py * (y1 - y0))) for px, py in stroke]
            for stroke in obj["points"]
        ]

    def _handles(self, ref: Ref, data: dict) -> dict[str, QPointF]:
        if ref.kind == "annot" or len(self.selection) != 1:
            return {}
        if data.get("type") in ("line", "arrow"):
            stroke = self._points(ref.page, data)[0]
            return {"p0": stroke[0], "p1": stroke[-1]}
        if any(abs(v) > 1e-3 for v in data.get("frame", (1, 0))[:2]) and all(
            abs(v) > 1e-3 for v in data["frame"][:4]
        ):
            return {}  # slanted
        r = self._quad(ref, data)
        c = r.center()
        corners = {"nw": r.topLeft(), "ne": r.topRight(), "sw": r.bottomLeft(),
                   "se": r.bottomRight()}  # fmt: skip
        sides = {"n": QPointF(c.x(), r.top()), "s": QPointF(c.x(), r.bottom()),
                 "w": QPointF(r.left(), c.y()), "e": QPointF(r.right(), c.y())}  # fmt: skip
        if data.get("type") == "text":
            return {k: sides[k] for k in ("w", "e")}
        if data.get("type", "image") == "image" and not self.cropping:
            return corners
        return corners | sides

    def _handle_at(self, pos: QPointF) -> str:
        for ref, data in self.selected():
            for name, p in self._handles(ref, data).items():
                if abs(p.x() - pos.x()) <= GRAB and abs(p.y() - pos.y()) <= GRAB:
                    return name
        return ""

    def _hits_object(self, n: int, obj: dict, pos: QPointF) -> bool:
        r = self._quad(Ref(n, "object", obj["id"]), obj)
        if obj.get("role") == "watermark":
            p = self._frame(n, obj).inverted().apply(pos.x(), pos.y())
            x0, y0, x1, y1 = obj["box"]
            return x0 <= p[0] <= x1 and y0 <= p[1] <= y1
        if not r.adjusted(-GRAB, -GRAB, GRAB, GRAB).contains(pos):
            return False
        if obj["type"] in ("line", "arrow", "ink"):
            reach = GRAB + obj["width"] * zoom_to_scale(self.canvas.zoom) / 2
            return any(
                distance(pos, a, b) <= reach
                for pts in self._points(n, obj)
                for a, b in (list(pairwise(pts)) or [(pts[0], pts[0])])
            )
        if obj["type"] in ("rect", "ellipse") and not obj["fill"]:
            # An empty frame is grabbed at its border, so that what it surrounds stays in reach.
            if obj["type"] == "ellipse":
                c, rx, ry = r.center(), max(1, r.width() / 2), max(1, r.height() / 2)
                off = abs(math.hypot((pos.x() - c.x()) / rx, (pos.y() - c.y()) / ry) - 1)
                return off * min(rx, ry) <= GRAB
            return not r.adjusted(GRAB, GRAB, -GRAB, -GRAB).contains(pos)
        return True

    def hit(self, pos: QPointF) -> tuple[int, str, object] | None:
        """What is under the mouse: (page, kind, reference or text run)."""
        n = self.canvas.page_at(pos)
        found = self.contents(n) if n is not None else None
        if not found:
            return None
        # A watermark covers the page: everything else goes first.
        objects = sorted(reversed(found["objects"]), key=lambda o: o.get("role") == "watermark")
        marks = [o for o in objects if o.get("role") == "watermark"]
        for obj in objects:
            if obj not in marks and self._hits_object(n, obj, pos):
                return n, "object", Ref(n, "object", obj["id"])
        p = self._to_page(n, pos)

        def inside(rect) -> bool:
            return rect[0] <= p.x() <= rect[2] and rect[1] <= p.y() <= rect[3]

        # A marker lies on its text: the text stays editable, the marker is reachable around it.
        for markup in (False, True):
            if markup:
                for run in reversed(found["runs"]):
                    if inside(run["rect"]):
                        return n, "run", run
            for annot in reversed(found["annots"]):
                if annot["markup"] is markup and inside(annot["rect"]):
                    return n, "annot", Ref(n, "annot", annot["xref"])
        for image in reversed(found["images"]):
            if inside(image["rect"]):
                return n, "image", Ref(n, "image", image["index"])
        for obj in marks:
            if self._hits_object(n, obj, pos):
                return n, "object", Ref(n, "object", obj["id"])
        return None

    def annot_at(self, pos: QPointF) -> tuple[Ref, dict] | None:
        """The comment or marker under the mouse while reading."""
        n = self.canvas.page_at(pos)
        if n is None:
            return None
        p = self._to_page(n, pos)
        for a in reversed(self.canvas.annots(n)):
            x0, y0, x1, y1 = a["rect"]
            if x0 <= p.x() <= x1 and y0 <= p.y() <= y1:
                return Ref(n, "annot", a["xref"]), a
        return None

    # ------------------------------------------------------------ mouse
    def press(self, event) -> None:
        pos = event.position()
        self._opening += 1
        if self.editor:
            typing = isinstance(self.editor, BoxEditor | NoteEditor)
            if not self.close_editor(apply=True) or typing:
                return  # it explains why it stays, or the click only finished the typing
        n = self.canvas.page_at(pos)
        if n is None:
            self.select([])
        elif self.tool == "edit":
            self._press_edit(event, n, pos)
        elif self.tool == "ink":
            self._drag = _Drag("ink", n, pos, pos, stroke=[pos])
        elif self.tool in ("note", "stamp"):
            self._place_annot(n, pos)
        elif self.tool in ("area", "ocr_area"):
            self.set_area(None)
            self._drag = _Drag("area", n, pos, pos)
        elif self.tool == "redact" and (mark := self._mark_at(pos)):
            self.select([mark])
        else:
            self.select([])
            self._drag = _Drag("draw", n, pos, pos)

    def _mark_at(self, pos: QPointF) -> Ref | None:
        """The place marked for redaction under the mouse."""
        found = self.annot_at(pos)
        return found[0] if found and found[1]["kind"] == "Redact" else None

    def _press_edit(self, event, n: int, pos: QPointF) -> None:
        if handle := self._handle_at(pos):
            self._drag = _Drag("resize", self.selection[0].page, pos, pos, handle)
            return
        hit = self.hit(pos)
        mods = Qt.KeyboardModifier
        extend = bool(event.modifiers() & (mods.ShiftModifier | mods.ControlModifier))
        if hit and hit[1] in _LISTS:
            ref = hit[2]
            if extend:
                rest = [r for r in self.selection if r.page == ref.page and r != ref]
                self.select(rest if ref in self.selection else [*rest, ref])
                return
            if ref not in self.selection:
                self.select([ref])
            self._drag = _Drag("move", n, pos, pos)
        elif hit and not extend:
            self.select([])
            # A click opens the text; dragging from here marks a section.
            self._drag = _Drag("marquee", n, pos, pos, run=hit[2])
        elif not hit and not extend and (para := self._para_border(n, pos)):
            self.select([])
            self._drag = _Drag("para", n, pos, pos, rect=para)
        else:
            if not extend:
                self.select([])
            self._drag = _Drag("marquee", n, pos, pos)

    def move(self, event) -> None:
        pos, drag, mods = event.position(), self._drag, event.modifiers()
        if drag is None:
            self._update_hover(pos)
            return
        if not drag.moved and (pos - drag.start).manhattanLength() < 4:
            return
        drag.moved = True
        page = self.canvas.page_rect(drag.page)
        pos = QPointF(min(max(pos.x(), page.left()), page.right()),
                      min(max(pos.y(), page.top()), page.bottom()))  # fmt: skip
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if drag.kind == "ink":
            if (pos - drag.stroke[-1]).manhattanLength() >= 2:
                drag.stroke.append(pos)
        elif drag.kind == "para" and shift:
            off = pos - drag.start
            along = abs(off.x()) >= abs(off.y())
            pos = QPointF(pos.x(), drag.start.y()) if along else QPointF(drag.start.x(), pos.y())
        elif drag.kind == "move":
            pos = self._snap(drag, pos, off=bool(mods & Qt.KeyboardModifier.AltModifier))
        elif drag.kind == "draw" and self.tool in SHAPES and shift:
            pos = self._regular(drag.start, pos)
        drag.keep_ratio = not shift
        drag.pos = pos
        self._repaint()

    def _regular(self, a: QPointF, b: QPointF) -> QPointF:
        """Shift: squares, circles, and lines in steps of 45 degrees."""
        d = b - a
        if self.tool in ("line", "arrow"):
            angle = round(math.atan2(d.y(), d.x()) / (math.pi / 4)) * math.pi / 4
            length = math.hypot(d.x(), d.y())
            return a + QPointF(math.cos(angle) * length, math.sin(angle) * length)
        side = max(abs(d.x()), abs(d.y()))
        return a + QPointF(math.copysign(side, d.x()), math.copysign(side, d.y()))

    def _snap(self, drag: _Drag, pos: QPointF, off: bool) -> QPointF:
        """Pull what is moved to the middle of the page and the edges of other things."""
        self._guides = []
        box = QRectF()
        for ref, data in self.selected():
            box = box.united(self._quad(ref, data))
        box.translate(pos - drag.start)
        found = self.contents(drag.page)
        if off or box.isEmpty() or not found:
            return pos
        page = self.canvas.page_rect(drag.page)
        xs, ys = [page.center().x()], [page.center().y()]
        for kind in ("object", "image"):
            name, key = _LISTS[kind]
            for d in found[name]:
                ref = Ref(drag.page, kind, d[key])
                if ref not in self.selection:
                    r = self._quad(ref, d)
                    xs += [r.left(), r.center().x(), r.right()]
                    ys += [r.top(), r.center().y(), r.bottom()]

        def nearest(targets, mine) -> tuple[float, float] | None:
            off_by, target = min(((t - v, t) for t in targets for v in mine),
                                 key=lambda c: abs(c[0]))  # fmt: skip
            return (off_by, target) if abs(off_by) <= SNAP else None

        shift = QPointF()
        if x := nearest(xs, (box.left(), box.center().x(), box.right())):
            shift.setX(x[0])
            self._guides.append((QPointF(x[1], page.top()), QPointF(x[1], page.bottom())))
        if y := nearest(ys, (box.top(), box.center().y(), box.bottom())):
            shift.setY(y[0])
            self._guides.append((QPointF(page.left(), y[1]), QPointF(page.right(), y[1])))
        return pos + shift

    def release_mouse(self) -> None:
        drag, self._drag = self._drag, None
        self._guides = []
        if drag is None:
            return
        match drag.kind:
            case "move" if drag.moved:
                self._commit_move(drag.page, drag.pos - drag.start)
            case "resize" if drag.moved:
                self._commit_resize(drag)
            case "para":
                self._commit_para(drag)
            case "marquee" if not drag.moved and drag.run:
                self.edit_run(drag.page, drag.run, drag.start)
            case "marquee" if drag.moved:
                self._commit_marquee(drag.page, QRectF(drag.start, drag.pos).normalized())
            case "area" if drag.moved:
                a, b = (
                    self._to_display(drag.page, drag.start),
                    self._to_display(drag.page, drag.pos),
                )
                box = QRectF(a, b).normalized()
                if min(box.width(), box.height()) < MIN_BOX:
                    pass
                elif self.tool == "ocr_area":
                    self.read_wanted.emit(drag.page, list(box.getCoords()))
                else:
                    self.set_area((drag.page, list(box.getCoords())))
            case "area" if self.tool == "ocr_area":
                if picture := self._picture_at(drag.page, drag.start):
                    self.read_wanted.emit(drag.page, picture)
            case "draw":
                self._commit_draw(drag)
            case "ink":
                self._commit_ink(drag)
        self._repaint()

    def _picture_at(self, n: int, pos: QPointF) -> list[float] | None:
        """The picture of the page under the mouse, as the page is seen."""
        p = self._to_page(n, pos)
        for x0, y0, x1, y1 in reversed(self.canvas.pictures(n)):
            if x0 <= p.x() <= x1 and y0 <= p.y() <= y1:
                return list(self.canvas.to_display(n).apply_rect((x0, y0, x1, y1)))
        return None

    def _para_of(self, n: int, run: dict) -> list[float] | None:
        """The paragraph a piece of text belongs to."""
        x0, y0, x1, y1 = run["rect"]
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        around = [
            r for r in (self.contents(n) or {}).get("paras", ())
            if r[0] <= x <= r[2] and r[1] <= y <= r[3]
        ]  # fmt: skip
        return min(around, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), default=None)

    def _para_box(self, n: int, rect: list[float]) -> QRectF:
        x0, y0, x1, y1 = self._m(n).apply_rect(tuple(rect))
        return QRectF(x0, y0, x1 - x0, y1 - y0).normalized().adjusted(-4, -3, 4, 3)

    @staticmethod
    def _grip(box: QRectF) -> QRectF:
        """Where a paragraph's frame shows that it can be moved."""
        return QRectF(box.left() - 11, box.top() - 11, 22, 22)

    def _para_border(self, n: int, pos: QPointF) -> list[float] | None:
        """The paragraph whose frame is under the mouse."""
        seen = self._hover[2] if self._hover and self._hover[1] == "para" else None
        if seen and self._hover[0] == n and self._grip(self._para_box(n, seen)).contains(pos):
            return seen
        for rect in (self.contents(n) or {}).get("paras", ()):
            box = self._para_box(n, rect)
            outer, inner = box.adjusted(-5, -5, 5, 5), box.adjusted(3, 3, -3, -3)
            if outer.contains(pos) and not inner.contains(pos):
                return rect
        return None

    def _commit_para(self, drag: _Drag) -> None:
        if not drag.moved:
            for run in (self.contents(drag.page) or {}).get("runs", ()):
                if "scan" not in run and self._para_of(drag.page, run) == drag.rect:
                    self.edit_run(drag.page, run)
                    return
            return
        m, delta = self._m(drag.page).inverted(), drag.pos - drag.start
        self.ask(drag.page, "move_text", {
            "rect": drag.rect, "dx": m.a * delta.x() + m.c * delta.y(),
            "dy": m.b * delta.x() + m.d * delta.y(),
        }, self.select_made(drag.page))  # fmt: skip

    def _commit_marquee(self, n: int, area: QRectF) -> None:
        """Select the things inside, or rewrite the text if there is nothing else."""
        self.select(self._inside(n, area))
        if self.selection:
            return
        box = QRectF(self._to_page(n, area.topLeft()), self._to_page(n, area.bottomRight()))
        box = box.normalized()
        for run in (self.contents(n) or {}).get("runs", ()):
            x0, y0, x1, y1 = run["rect"]
            if "scan" not in run and box.contains(QPointF((x0 + x1) / 2, (y0 + y1) / 2)):
                self.edit_section(n, list(box.getCoords()))
                return

    def _inside(self, n: int, area: QRectF) -> list[Ref]:
        found, out = self.contents(n) or {}, []
        for kind, (name, key) in _LISTS.items():
            for d in found.get(name, ()):
                ref = Ref(n, kind, d[key])
                if area.contains(self._quad(ref, d)):
                    out.append(ref)
        return out

    def double_click(self, event) -> None:
        if self.tool != "edit":
            self.press(event)
            return
        hit = self.hit(event.position())
        if hit and hit[1] in ("object", "annot"):
            self._drag = None
            self.open(hit[2])
        elif (
            hit and hit[1] == "run" and "scan" not in hit[2]
            # The first click has opened the editor for the line.
            and type(self.editor) is RunEditor and self.editor.state == "same"
        ):  # fmt: skip
            self.edit_paragraph(hit[0], hit[2])

    def open(self, ref: Ref) -> None:
        """Edit the contents of an object: its text or comment."""
        data = self._data(ref)
        if data is None:
            return
        if ref.kind == "annot":
            self.edit_note(ref, data)
        elif data.get("type") == "text":
            self.edit_text_object(ref, data)

    def _update_hover(self, pos: QPointF) -> None:
        shape, hover = Qt.CursorShape.CrossCursor, None
        if self.tool == "edit":
            handle = self._handle_at(pos)
            hover = None if handle else self.hit(pos)
            n = self.canvas.page_at(pos)
            grip = self._hover and self._hover[0] == n and self._hover[1] in ("run", "para")
            if grip and not handle and (rect := self._hovered_para()):
                grip = self._grip(self._para_box(n, rect)).contains(pos)
                hover = (n, "para", rect) if grip else hover
            if not hover and not handle and n is not None and (rect := self._para_border(n, pos)):
                hover = (n, "para", rect)
            if handle:
                shape = {
                    "nw": Qt.CursorShape.SizeFDiagCursor, "se": Qt.CursorShape.SizeFDiagCursor,
                    "ne": Qt.CursorShape.SizeBDiagCursor, "sw": Qt.CursorShape.SizeBDiagCursor,
                    "n": Qt.CursorShape.SizeVerCursor, "s": Qt.CursorShape.SizeVerCursor,
                    "e": Qt.CursorShape.SizeHorCursor, "w": Qt.CursorShape.SizeHorCursor,
                }.get(handle, Qt.CursorShape.CrossCursor)  # fmt: skip
            elif hover:
                text = hover[1] == "run"
                shape = Qt.CursorShape.IBeamCursor if text else Qt.CursorShape.SizeAllCursor
            else:
                shape = Qt.CursorShape.ArrowCursor
        elif self.tool == "redact" and self._mark_at(pos):
            shape = Qt.CursorShape.PointingHandCursor
        elif self.tool == "ocr_area" and (n := self.canvas.page_at(pos)) is not None:
            if self._picture_at(n, pos):
                shape = Qt.CursorShape.PointingHandCursor
        elif self.tool == "add_text":
            shape = Qt.CursorShape.IBeamCursor
        self.canvas.viewport().setCursor(QCursor(shape))
        if hover != self._hover:
            self._hover = hover
            self._repaint()

    def _hovered_para(self) -> list[float] | None:
        """The paragraph that is shown with a frame."""
        n, kind, what = self._hover
        if kind == "para":
            return what
        return self._para_of(n, what) if kind == "run" and "scan" not in what else None

    def leave(self) -> None:
        if self._hover:
            self._hover = None
            self._repaint()

    # ------------------------------------------------------------ keyboard
    def key(self, event) -> bool:
        """True if the key was used."""
        key, mods = event.key(), event.modifiers()
        if key == Qt.Key.Key_Escape:
            if self._drag:
                self._drag = None
                self._guides = []
                self._repaint()
            elif self.area:
                self.set_area(None)
            elif self.cropping:
                self.set_cropping(False)
            elif self.tool != "edit":
                self.tool_finished.emit()
            elif self.selection:
                self.select([])
            else:
                return False
            return True
        if not self.selection:
            return False
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
            self.open(self.selection[0])
            return True
        step = 10.0 if mods & Qt.KeyboardModifier.ShiftModifier else 1.0
        delta = {
            Qt.Key.Key_Left: QPointF(-step, 0), Qt.Key.Key_Right: QPointF(step, 0),
            Qt.Key.Key_Up: QPointF(0, -step), Qt.Key.Key_Down: QPointF(0, step),
        }.get(key)  # fmt: skip
        if delta is None:
            return False
        self._nudge += delta  # points; several presses become one step to undo
        self._nudge_timer.start()
        self._repaint()
        return True

    def _apply_nudge(self) -> None:
        delta, self._nudge = self._nudge, QPointF()
        if self.selection and not delta.isNull():
            self._commit_move(self.selection[0].page, delta * zoom_to_scale(self.canvas.zoom))

    # ------------------------------------------------------------ asking for changes
    def ask(self, page: int, action: str, args: dict, then=None) -> None:
        self.edit_requested.emit(page, action, args, then)

    def select_made(self, page: int) -> Callable[[dict], None]:
        def then(made: dict) -> None:
            if self.tool != "edit":
                return
            if "annot" in made:
                self.select([Ref(page, "annot", made["annot"])])
            else:
                self.select([Ref(page, "object", i) for i in made.get("made", ())])

        return then

    def _refs(self, kind: str) -> list:
        return [r.key for r in self.selection if r.kind == kind]

    def _commit_move(self, page: int, delta: QPointF) -> None:
        m = self._m(page).inverted()
        dx = m.a * delta.x() + m.c * delta.y()
        dy = m.b * delta.x() + m.d * delta.y()
        chosen = [(r, d) for r, d in self.selected() if r.kind != "annot" or d["movable"]]
        if not chosen:
            return
        boxes = [self._quad(r, d).translated(delta) for r, d in chosen]
        self._ghost(page, lambda p: self._paint_boxes(p, boxes))
        annots = [r for r, _ in chosen if r.kind == "annot"]

        def then(made: dict) -> None:
            self.select([*(Ref(page, "object", i) for i in made.get("made", ())), *annots])

        self.ask(page, "move", {
            "ids": self._refs("object"), "pictures": self._refs("image"),
            "annots": [r.key for r in annots], "dx": dx, "dy": dy,
        }, then)  # fmt: skip

    def _resized(self, drag: _Drag, ref: Ref, data: dict) -> QRectF:
        """New bounding rectangle in viewport coordinates."""
        r, d, h = self._quad(ref, data), drag.pos - drag.start, drag.handle
        left, top, right, bottom = r.left(), r.top(), r.right(), r.bottom()
        low = MIN_BOX * zoom_to_scale(self.canvas.zoom)
        if "w" in h:
            left = min(left + d.x(), right - low)
        if "e" in h:
            right = max(right + d.x(), left + low)
        if "n" in h:
            top = min(top + d.y(), bottom - low)
        if "s" in h:
            bottom = max(bottom + d.y(), top + low)
        if self.cropping:
            new = QRectF(QPointF(left, top), QPointF(right, bottom))
            return new.intersected(self._full_image(ref, data))
        if data.get("type", "image") in ("image", "ink") and len(h) == 2 and drag.keep_ratio:
            ratio = r.width() / max(1e-6, r.height())
            w, ht = right - left, bottom - top
            if w > ht * ratio:
                w = ht * ratio
            else:
                ht = w / ratio
            left, right = (right - w, right) if "w" in h else (left, left + w)
            top, bottom = (bottom - ht, bottom) if "n" in h else (top, top + ht)
        return QRectF(QPointF(left, top), QPointF(right, bottom))

    def _commit_resize(self, drag: _Drag) -> None:
        chosen = self.selected()
        if not chosen:
            return
        ref, data = chosen[0]
        if drag.handle in ("p0", "p1"):
            ends = self._line_ends(drag, ref, data)
            m = self._frame(ref.page, data).inverted()
            box, points = line_box(*(m.apply(p.x(), p.y()) for p in ends))
            path = self._shape_path(data["type"], *ends)
            self._ghost(ref.page, lambda p: self._paint_outline_path(p, path))
            values = {"box": box, "points": points}
            self.ask(ref.page, "update", {"id": ref.key, "values": values})
            return
        r = self._resized(drag, ref, data)
        corners = (r.left(), r.top(), r.right(), r.bottom())
        if self.cropping:
            self._crop_image(ref, data, r)
            return
        self._ghost(ref.page, lambda p: self._paint_boxes(p, [r]))
        if ref.kind == "image":
            rect = self._m(ref.page).inverted().apply_rect(corners)
            self.ask(ref.page, "resize_picture", {"index": ref.key, "rect": list(rect)},
                     self.select_made(ref.page))  # fmt: skip
            return
        values = {"box": list(self._frame(ref.page, data).inverted().apply_rect(corners))}
        if data["type"] == "text":
            values["fit"] = False
        self.ask(ref.page, "update", {"id": ref.key, "values": values})

    def _full_box(self, data: dict) -> list[float]:
        """Where the whole image would lie, in the frame of the object."""
        x0, y0, x1, y1 = data["box"]
        left, top, right, bottom = data["crop"]
        w, h = (x1 - x0) / (right - left), (y1 - y0) / (bottom - top)
        return [x0 - left * w, y0 - top * h, x0 + (1 - left) * w, y0 + (1 - top) * h]

    def _full_image(self, ref: Ref, data: dict) -> QRectF:
        if ref.kind == "image":
            return self._quad(ref, data)
        x0, y0, x1, y1 = self._frame(ref.page, data).apply_rect(tuple(self._full_box(data)))
        return QRectF(x0, y0, x1 - x0, y1 - y0)

    def _crop_image(self, ref: Ref, data: dict, r: QRectF) -> None:
        def within(box, full) -> list[float]:
            w, h = full[2] - full[0], full[3] - full[1]
            parts = ((box[0] - full[0]) / w, (box[1] - full[1]) / h,
                     (box[2] - full[0]) / w, (box[3] - full[1]) / h)  # fmt: skip
            return [min(1.0, max(0.0, v)) for v in parts]

        corners = r.getCoords()
        self._ghost(ref.page, lambda p: self._paint_boxes(p, [r]))
        if ref.kind == "image":
            rect = self._m(ref.page).inverted().apply_rect(corners)
            crop = within(corners, self._quad(ref, data).getCoords())

            def then(made: dict) -> None:
                self.select_made(ref.page)(made)
                self.set_cropping(True)

            self.ask(ref.page, "crop_picture",
                     {"index": ref.key, "crop": crop, "box": list(rect)}, then)  # fmt: skip
            return
        box = list(self._frame(ref.page, data).inverted().apply_rect(corners))
        values = {"box": box, "crop": within(box, self._full_box(data))}
        self.ask(ref.page, "update", {"id": ref.key, "values": values,
                                      "label": "Bild zuschneiden"})  # fmt: skip

    def _line_ends(self, drag: _Drag, ref: Ref, data: dict) -> tuple[QPointF, QPointF]:
        stroke = self._points(ref.page, data)[0]
        if drag.handle == "p0":
            return drag.pos, stroke[-1]
        return stroke[0], drag.pos

    def _commit_draw(self, drag: _Drag) -> None:
        n, tool = drag.page, self.tool
        a, b = self._to_display(n, drag.start), self._to_display(n, drag.pos)
        box = [min(a.x(), b.x()), min(a.y(), b.y()), max(a.x(), b.x()), max(a.y(), b.y())]
        if tool == "add_text":
            self._new_text(n, box, drag.moved and box[2] - box[0] > 20)
        elif tool == "add_image":
            self._place_image(n, box)
        elif tool == "sign":
            self._place_signature(n, box, drag.moved and box[2] - box[0] > 20)
        elif tool == "tick":
            self._place_tick(n, box, drag.moved and box[3] - box[1] >= MIN_BOX)
        elif tool == "seal":
            self._place_seal(n, box, drag.moved and box[2] - box[0] > 40 and box[3] - box[1] > 16)
        elif tool == "redact":
            if drag.moved and min(box[2] - box[0], box[3] - box[1]) >= MIN_BOX:
                rect = QRectF(drag.start, drag.pos).normalized()
                self._ghost(n, lambda p: self._paint_mark(p, rect))
                inside = self.canvas.to_display(n).inverted().apply_rect(tuple(box))
                self.ask(n, "redact", {"rects": [list(inside)]})
        elif drag.moved and max(box[2] - box[0], box[3] - box[1]) >= MIN_BOX:
            obj = {"type": tool, "box": box, **{k: self.style[k] for k in SHAPE_STYLE}}
            if tool in ("line", "arrow"):
                obj["fill"] = None
                obj["box"], obj["points"] = line_box((a.x(), a.y()), (b.x(), b.y()))
            path, style = self._shape_path(tool, drag.start, drag.pos), dict(self.style)
            self._ghost(n, lambda p: self._paint_path(p, path, tool, style))
            self.ask(n, "add", {"objects": [obj], "label": "Form hinzufügen"},
                     self.select_made(n))  # fmt: skip
            self.tool_finished.emit()

    def _commit_ink(self, drag: _Drag) -> None:
        n, style = drag.page, dict(self.style)
        pts = [self._to_display(n, p) for p in drag.stroke]
        box, points = relative([simplify([(p.x(), p.y()) for p in pts], 0.3)])
        path = _polyline(drag.stroke)
        self._ghost(n, lambda p: self._paint_path(p, path, "ink", style))
        obj = {"type": "ink", "box": box, "points": points,
               **{k: style[k] for k in ("stroke", "width", "opacity")}}  # fmt: skip
        self.ask(n, "add", {"objects": [obj], "label": "Freihand zeichnen"})

    def _place_image(self, n: int, box: list[float]) -> None:
        def chosen(path: str) -> None:
            self.ask(n, "add", {"objects": [{"type": "image", "path": path, "box": box}],
                                "label": "Bild hinzufügen"}, self.select_made(n))  # fmt: skip

        self.tool_finished.emit()
        self.image_wanted.emit(chosen)

    def _place_signature(self, n: int, box: list[float], dragged: bool) -> None:
        if not self.signature:
            return
        picture = self.signature[0] == "image"
        ratio = self.signature[-1]
        w = box[2] - box[0] if dragged else 150.0
        h = w * ratio
        page_w, page_h = self.canvas.page_size(n)
        x, y = (box[0], box[1]) if dragged else (box[0] - w / 2, box[1] - h / 2)
        x, y = min(max(0, x), max(0, page_w - w)), min(max(0, y), max(0, page_h - h))
        if picture:
            obj = {"type": "image", "path": self.signature[1], "box": [x, y, x + w, y + h]}
        else:
            obj = {"type": "ink", "box": [x, y, x + w, y + h], "points": self.signature[0],
                   "stroke": PEN, "width": max(0.8, w / 90)}  # fmt: skip
        self.ask(n, "add", {"objects": [obj], "label": "Unterschrift einfügen"},
                 self.select_made(n))  # fmt: skip
        self.tool_finished.emit()

    def _place_seal(self, n: int, box: list[float], dragged: bool) -> None:
        """Where the note of a digital signature goes: the box drawn, or one around the click."""
        if not dragged:
            w, h = SEAL_SIZE
            box = [box[0] - w / 2, box[1] - h / 2, box[0] + w / 2, box[1] + h / 2]
        page_w, page_h = self.canvas.page_size(n)
        dx = max(0.0, -box[0]) - max(0.0, box[2] - page_w)
        dy = max(0.0, -box[1]) - max(0.0, box[3] - page_h)
        self.tool_finished.emit()
        self.seal_placed.emit(n, [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy])

    def _place_tick(self, n: int, box: list[float], dragged: bool) -> None:
        """The tool stays: there is often more than one thing to tick."""
        kind = self.style["tick"]
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        if kind == "date":
            size = min(40.0, box[3] - box[1]) if dragged else self.style["size"]
            left, top = (box[0], box[1]) if dragged else (x, y - 0.6 * size)
            text = QDate.currentDate().toString("dd.MM.yyyy")
            right = min(left + 7 * size, self.canvas.page_size(n)[0])
            obj = {**{k: self.style[k] for k in TEXT_STYLE}, "type": "text", "text": text,
                   "color": PEN, "size": size, "box": [left, top, right, top + size],
                   "fit": True}  # fmt: skip
        else:
            half = max(box[3] - box[1], box[2] - box[0]) / 2 if dragged else TICK_SIZE / 2
            obj = {"type": "ink", "box": [x - half, y - half, x + half, y + half],
                   "points": TICKS[kind], "stroke": PEN,
                   "width": max(0.8, 0.28 * half)}  # fmt: skip
        self.ask(n, "add", {"objects": [obj], "label": "Ankreuzen"})

    def _place_annot(self, n: int, pos: QPointF) -> None:
        if self.tool == "note":
            self.new_note(n, pos)
            return
        p, text = self._to_page(n, pos), self.style["stamp"]
        self.ask(n, "stamp", {"x": p.x(), "y": p.y(), "text": text,
                              "colour": STAMPS.get(text, "#b42318")},
                 self.select_made(n))  # fmt: skip
        self.tool_finished.emit()

    # ------------------------------------------------------------ commands
    def delete(self) -> None:
        if not self.selection:
            return
        page = self.selection[0].page
        args = {"ids": self._refs("object"), "pictures": self._refs("image"),
                "annots": self._refs("annot")}  # fmt: skip
        self.select([])
        self.ask(page, "remove", args)

    def order(self, front: bool) -> None:
        if ids := self._refs("object"):
            self.ask(self.selection[0].page, "order", {"ids": ids, "front": front})

    def shown_size(self, n: int) -> tuple[float, float]:
        """Width and height in points of page ``n`` as it is seen."""
        return self.canvas.page_size(n)

    def shown_rect(self, ref: Ref, data: dict) -> tuple[float, float, float, float]:
        """Where something lies, in points from the top left of the page as it is seen."""
        return self.canvas.to_display(ref.page).apply_rect(tuple(data["rect"]))

    def place(self, wanted: list[tuple[Ref, tuple[float, float, float, float]]]) -> None:
        """Puts objects and pictures of one page into the given rectangles (see :meth:`shown_rect`)."""
        wanted = [(r, box) for r, box in wanted if r.kind in ("object", "image")]
        if not wanted:
            return
        n = wanted[0][0].page
        to_page = self.canvas.to_display(n).inverted()

        objects = [(ref, box) for ref, box in wanted if ref.kind == "object"]
        pictures = [(ref, box) for ref, box in wanted if ref.kind == "image"]
        args = {"ids": [ref.key for ref, _ in objects],
                "pictures": [ref.key for ref, _ in pictures],
                "rects": [list(to_page.apply_rect(box)) for _, box in objects + pictures]}  # fmt: skip
        self.ask(n, "place", args, self.select_made(n))

    def replace_image(self, path: str) -> None:
        if len(self.selection) == 1:
            ref = self.selection[0]
            key = "id" if ref.kind == "object" else "index"
            self.ask(ref.page, "image_replace", {key: ref.key, "path": path})

    def set_style(self, **values) -> None:
        """Style for what is selected or being typed, otherwise for what comes next."""
        self.style.update(values)
        if isinstance(self.editor, BoxEditor):
            self.editor.set_style(**values)
            return
        ids = []
        for ref, data in self.selected():
            if ref.kind == "annot" and data["markup"] and "mark" in values:
                self.ask(ref.page, "annot_colour", {"xref": ref.key, "colour": values["mark"]})
            elif ref.kind == "object":
                names = {"text": TEXT_STYLE, "image": ("opacity",)}.get(data["type"], SHAPE_STYLE)
                if any(k in names for k in values):
                    ids.append(ref.key)
        if ids:
            self.ask(self.selection[0].page, "style", {"ids": ids, "values": values})

    def copy(self) -> list[dict]:
        """The selected things, to be pasted with :meth:`paste`."""
        out = []
        for ref, data in self.selected():
            if ref.kind == "object":
                out.append({"clone": {"page": ref.page, "id": ref.key}, "box": data["box"]})
            elif ref.kind == "image":
                out.append({"clone": {"page": ref.page, "picture": ref.key}})
        return out

    def paste(self, objects: list[dict]) -> None:
        n = self.canvas.current_page
        shifted = [
            {**o, "box": [v + 12 for v in o["box"]]}
            if "box" in o and o["clone"]["page"] == n
            else o
            for o in objects
        ]
        self.ask(n, "add", {"objects": shifted, "label": "Objekte einfügen"}, self.select_made(n))

    def paste_image(self, path: str) -> None:
        n = self.canvas.current_page
        w, h = self.canvas.page_size(n)
        obj = {"type": "image", "path": path, "box": [w / 2, h / 2, w / 2, h / 2]}
        self.ask(n, "add", {"objects": [obj], "label": "Bild einfügen"}, self.select_made(n))

    def paste_text(self, text: str) -> None:
        n = self.canvas.current_page
        w, h = self.canvas.page_size(n)
        obj = {"type": "text", "text": text[:5000], "box": [w * 0.15, h * 0.4, w * 0.85, h * 0.5],
               **{k: self.style[k] for k in TEXT_STYLE}}  # fmt: skip
        self.ask(n, "add", {"objects": [obj], "label": "Text einfügen"}, self.select_made(n))

    def mark(self, kind: str) -> bool:
        """Mark the selected text. False if there is none."""
        areas = self.canvas.selected_areas()
        colour = self.style["mark"] if kind == "highlight" else "#d0312d"
        for n, rects in areas:
            self.ask(n, "markup", {"kind": kind, "rects": [list(r) for r in rects],
                                   "colour": colour})  # fmt: skip
        return bool(areas)

    # ------------------------------------------------------------ editors on the page
    def _drop_editor(self) -> None:
        editor, self.editor = self.editor, None
        if editor:
            editor.hide()
            editor.deleteLater()

    def close_editor(self, *, apply: bool, force: bool = False) -> bool:
        """Finish typing. False if the editor has to stay open."""
        editor = self.editor
        if editor is None:
            return True
        if apply and not editor.can_finish():
            if not force:
                return False
            apply = False
        self._drop_editor()
        if apply:
            editor.apply()
        else:
            self._preview = None
        self.canvas.setFocus()
        self.selection_changed.emit()
        self._repaint()
        return True

    def place_editor(self) -> None:
        """The page moved or was zoomed."""
        if self.editor and self.editor.page < self.canvas.page_count:
            self.editor.place()

    def _open_editor(self, editor) -> None:
        self._drop_editor()
        self.editor = editor
        editor.done.connect(lambda apply: self.close_editor(apply=apply))
        editor.place()
        editor.show()
        editor.focus()
        self.selection_changed.emit()

    def _new_text(self, n: int, box: list[float], sized: bool) -> None:
        style = {k: self.style[k] for k in TEXT_STYLE}
        if sized:
            obj = {"type": "text", "box": box}
        else:  # a click: the line starts there and grows with the text
            y = box[1] - style["size"] * 0.6
            right = max(box[0] + 40, self.canvas.page_size(n)[0] - 10)
            obj = {"type": "text", "box": [box[0], y, right, y + style["size"]], "fit": True}

        def apply(text: str, style: dict) -> None:
            if text.strip():
                self.ask(n, "add", {"objects": [{**obj, **style, "text": text}],
                                    "label": "Text hinzufügen"}, self.select_made(n))  # fmt: skip

        def area() -> QRectF:
            r, k = self.canvas.page_rect(n), zoom_to_scale(self.canvas.zoom)
            x0, y0, x1, y1 = obj["box"]
            return QRectF(r.x() + x0 * k, r.y() + y0 * k, (x1 - x0) * k, (y1 - y0) * k)

        self._open_editor(BoxEditor(self, n, area, "", style, apply, grow=not sized))
        self.tool_finished.emit()

    def edit_text_object(self, ref: Ref, data: dict) -> None:
        def apply(text: str, style: dict) -> None:
            if not text.strip():
                self.ask(ref.page, "remove", {"ids": [ref.key]})
            elif text != data["text"] or any(style[k] != data[k] for k in style):
                values = {"text": text, **style}
                self.ask(ref.page, "update", {"id": ref.key, "values": values})

        style = {k: data[k] for k in TEXT_STYLE}
        area = lambda: self._quad(ref, data)  # noqa: E731
        self._open_editor(BoxEditor(self, ref.page, area, data["text"], style, apply,
                                    grow=bool(data.get("fit"))))  # fmt: skip

    def edit_run(self, n: int, run: dict, pos: QPointF | None = None) -> None:
        """Edit the text at a place: its whole paragraph, or the line if that is all there is."""
        if "scan" in run:
            self.edit_line(n, run)
        else:
            self.edit_paragraph(n, run, pos=pos, clicked=True)

    def edit_line(self, n: int, run: dict) -> None:
        self.clear_preview()
        self._open_editor(RunEditor(self, n, run))

    def edit_section(
        self, n: int, rect: list[float], typed: str | None = None, run: dict | None = None
    ) -> None:
        """Rewrite everything in a part of the page; ``typed`` is what was already changed."""
        before = self.editor

        def ready(found: dict, _payload) -> None:
            if self.editor is not before:
                return
            self.clear_preview()
            editor = SectionEditor(self, n, found, run)
            self._open_editor(editor)
            if typed is not None:
                editor.set_text(typed)

        def wrong(_code: str, message: str) -> None:
            if self.editor is not before:
                return
            if isinstance(before, ParagraphEditor):
                before._show(before.state, message)
            elif run:
                self.edit_line(n, run)
            else:
                self.refused.emit(message)

        self._worker.request(
            "section", {"session": self._session, "page": n, "rect": rect}, ready, wrong,
            priority=2, group=f"{self._group}:preview",
        )  # fmt: skip

    def edit_paragraph(
        self, n: int, run: dict, typed: tuple[str, str] | None = None,
        pos: QPointF | None = None, clicked: bool = False,
    ) -> None:  # fmt: skip
        """Edit the whole block around a run; ``typed`` is what was already changed in it.

        After a mere click, a line that stands alone or is in no block is edited by itself.
        """
        before = self.editor
        self._opening += 1
        turn = self._opening
        share = 1.0
        if pos is not None:
            left, _, right, _ = self._m(n).apply_rect(tuple(run["rect"]))
            share = max(0.0, min((pos.x() - left) / max(1.0, right - left), 1.0))
        x0, y0, x1, y1 = run["rect"]
        along = run["dir"][0]
        at = {"x": (x0 + x1) / 2, "y": run["origin"][1]} if along else {
            "x": run["origin"][0], "y": (y0 + y1) / 2}  # fmt: skip

        def ready(block: dict, _payload) -> None:
            if self.editor is not before:
                return  # something else was clicked meanwhile
            if clicked:
                if turn != self._opening or self.tool != "edit":
                    return
                alone = block["lines"] == 1 and block["text"].strip() == run["text"].strip()
                if alone:
                    self.edit_line(n, run)
                    return
            self.clear_preview()
            editor = ParagraphEditor(self, n, block, run)
            self._open_editor(editor)
            if pos is not None and (start := block["text"].find(run["text"].strip())) >= 0:
                editor.put_caret(start + round(share * len(run["text"])))
            if typed:
                editor.replace_first(*typed)

        def wrong(_code: str, message: str) -> None:
            if clicked:
                if turn != self._opening or self.editor is not before or self.tool != "edit":
                    return
                # Not as it is, but perhaps as a box of its own.
                if rect := self._para_of(n, run):
                    self.edit_section(n, [rect[0] - 1, rect[1] - 1, rect[2] + 1, rect[3] + 1],
                                      run=run)  # fmt: skip
                else:
                    self.edit_line(n, run)
            elif self.editor is before and isinstance(before, RunEditor):
                before._show(before.state, message)

        self._worker.request(
            "paragraph", {"session": self._session, "page": n, **at}, ready, wrong,
            priority=2, group=f"{self._group}:preview",
        )  # fmt: skip

    def new_note(self, n: int, pos: QPointF) -> None:
        p = self._to_page(n, pos)

        def apply(text: str) -> None:
            if text.strip():
                self.ask(n, "note", {"x": p.x(), "y": p.y(), "text": text.strip()},
                         self.select_made(n))  # fmt: skip

        def area() -> QRectF:
            x, y = self._m(n).apply(p.x(), p.y())
            return QRectF(x, y, 20, 20)

        self._open_editor(NoteEditor(self, n, area, "", apply))
        self.tool_finished.emit()

    def edit_note(self, ref: Ref, data: dict) -> None:
        def apply(text: str) -> None:
            if text.strip() != data["text"]:
                self.ask(ref.page, "annot_text", {"xref": ref.key, "text": text.strip()})

        def remove() -> None:
            self.close_editor(apply=False)
            self.select([])
            self.ask(ref.page, "remove", {"annots": [ref.key]})

        area = lambda: self._quad(ref, data)  # noqa: E731
        editor = NoteEditor(self, ref.page, area, data["text"], apply)
        editor.offer_delete(remove)
        self._open_editor(editor)

    # ------------------------------------------------------------ form fields
    def edit_field(self, n: int, field: dict, *, pressed: bool = True) -> None:
        """Let a field be filled; a pressed box or button changes at once."""
        editor = FieldEditor(self, n, field)
        editor.leave.connect(self._next_field)
        self._open_editor(editor)
        if pressed and field["kind"] in ("check", "radio"):
            editor.field.switched.emit()
        elif pressed and field["kind"] == "choice":
            editor.field.showPopup()

    def fill(self, n: int, field: dict, value: str) -> None:
        if field.get("blank"):
            self._fill_blank(n, field, value)
            return
        if field["kind"] == "radio":
            for f in self.canvas.fields(n) or ():
                if f["kind"] == "radio" and f["name"] == field["name"]:
                    f["value"] = ""
        field["value"] = value  # until the page has been read again
        self.ask(n, "field", {"xref": field["xref"], "value": value})

    def _fill_blank(self, n: int, field: dict, value: str) -> None:
        """An empty place of a form without fields: write on it, or tick it."""
        x0, y0, x1, y1 = self.canvas.to_display(n).apply_rect(tuple(field["rect"]))
        if field["kind"] == "check":
            if not value:
                return  # a tick that was set is taken away with Undo or by editing
            half = 0.4 * min(x1 - x0, y1 - y0)
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            obj = {"type": "ink", "box": [x - half, y - half, x + half, y + half],
                   "points": TICKS["check"], "stroke": PEN, "width": max(0.8, 0.28 * half)}  # fmt: skip
            label = "Ankreuzen"
        else:
            value = value.strip()
            if not value:
                return
            size = field["size"] or 10.0
            obj = {**{k: self.style[k] for k in TEXT_STYLE}, "type": "text", "text": value,
                   "color": PEN, "size": size, "box": [x0 + 1, y1 - 1.3 * size, x1, y1],
                   "fit": True}  # fmt: skip
            label = "Ausfüllen"
        field["value"] = value  # until the page has been read again
        self.ask(n, "add", {"objects": [obj], "label": label})

    def _next_field(self, step: int) -> None:
        editor = self.editor
        n, xref = editor.page, editor.data["xref"]
        self.close_editor(apply=True)
        self.go_to_field(n, xref, step)

    def first_field(self) -> None:
        """The first field from the page shown on; then those on the pages before it."""
        self._from_start = True
        self._wrap = self.canvas.current_page > 0
        self.go_to_field(self.canvas.current_page, None, 1)

    def go_to_field(self, n: int, after: int | None, step: int) -> None:
        """The next field that can be filled, also on the pages that follow."""
        self._seek = None
        while 0 <= n < self.canvas.page_count:
            fields = self.canvas.fields(n)
            if fields is None:
                self._seek = (n, after, step)  # goes on once the page has been read
                self.canvas.read_page(n)
                return
            xrefs = [f["xref"] for f in fields]
            todo = fields if step > 0 else fields[::-1]
            if after in xrefs:
                at = xrefs.index(after)
                todo = fields[at + 1 :] if step > 0 else fields[:at][::-1]
            for f in todo:
                if not f["locked"] and not (f.get("blank") and f["value"]):
                    self._from_start = self._wrap = False
                    self.canvas.show_area(n, f["rect"])
                    self.edit_field(n, f, pressed=False)
                    return
            n, after = n + step, None
        if self._from_start and self._wrap:
            self._wrap = False
            self.go_to_field(0, None, 1)
        elif self._from_start:
            self._from_start = False
            self.nothing_to_fill.emit()

    def fields_ready(self, n: int) -> None:
        if self._seek and self._seek[0] == n:
            self.go_to_field(*self._seek)
        self._repaint()

    # ------------------------------------------------------------ preview of a text change
    def preview(
        self, n: int, args: dict, done: Callable[[dict], None], failed: Callable[[str, str], None]
    ) -> None:
        """Render the page as the change would make it look."""
        page = self.canvas.page_rect(n)
        view = page.intersected(QRectF(self.canvas.viewport().rect()))
        if view.isEmpty():
            return
        dpr = self.canvas.devicePixelRatioF()
        clip = [
            math.floor((view.left() - page.left()) * dpr),
            math.floor((view.top() - page.top()) * dpr),
            math.ceil((view.right() - page.left()) * dpr),
            math.ceil((view.bottom() - page.top()) * dpr),
        ]
        key, editor = (self.canvas.page_key(n), self.canvas.zoom), self.editor
        group = f"{self._group}:preview"
        self._worker.cancel(group)

        def ready(info: dict, data) -> None:
            if self.editor is editor:
                img = QImage(data, info["w"], info["h"], info["stride"],
                             QImage.Format.Format_RGB888)  # fmt: skip
                area = QRectF(clip[0] / dpr, clip[1] / dpr, info["w"] / dpr, info["h"] / dpr)
                self._preview = (key, area, QPixmap.fromImage(img))
                self._repaint()
                done(info.get("made") or {})

        def wrong(code: str, message: str) -> None:
            if self.editor is editor:
                self.clear_preview()
                failed(code, message)

        self._worker.request(
            "preview",
            {"session": self._session, "page": n, "action": editor.action, "args": args,
             "scale": zoom_to_scale(self.canvas.zoom) * dpr, "clip": clip},
            ready, wrong, priority=2, group=group, timeout_ms=60_000,
        )  # fmt: skip

    def clear_preview(self) -> None:
        self._worker.cancel(f"{self._group}:preview")
        if self._preview:
            self._preview = None
            self._repaint()

    # ------------------------------------------------------------ painting
    def _ghost(self, page: int, paint: Callable[[QPainter], None]) -> None:
        self._ghosts.append(_Ghost(page, self.canvas.page_key(page), paint))

    def paint(self, painter: QPainter, n: int, rect: QRectF) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.active and (fields := self.canvas.fields(n)):
            paint_fields(painter, fields, self._m(n))
        if self._preview and self._preview[0] == (self.canvas.page_key(n), self.canvas.zoom):
            _, area, pixmap = self._preview
            painter.drawPixmap(area.translated(rect.topLeft()), pixmap, QRectF(pixmap.rect()))
        for ghost in self._ghosts:
            if ghost.page == n:
                ghost.paint(painter)
        accent = QColor(theme.LIGHT.accent)  # pages are white in both themes
        live = isinstance(self.editor, RunEditor | ParagraphEditor)
        if live and self.editor.page == n and not self._preview:
            self._outline(painter, self._m(n).apply_rect(tuple(self.editor.rect)), accent)
        if self._hover and self._hover[0] == n and not self._drag and not self.editor:
            self._paint_hover(painter, accent)
        dragging = self._drag and self._drag.moved and self._drag.kind in ("move", "resize")
        for ref, data in self.selected():
            if ref.page == n and not dragging and not self.editor:
                self._paint_selected(painter, ref, data, accent)
        if self.area and self.area[0] == n:
            tint = QColor(accent)
            tint.setAlpha(30)
            painter.fillRect(self.area_rect(), tint)
            self._paint_boxes(painter, [self.area_rect()])
        if self._drag and self._drag.page == n:
            self._paint_drag(painter, self._drag, accent)
            for a, b in self._guides:
                painter.setPen(QPen(QColor(theme.GUIDE), 1, Qt.PenStyle.DashLine))
                painter.drawLine(a, b)
        painter.restore()

    @staticmethod
    def _outline(painter, box, colour, style=Qt.PenStyle.SolidLine) -> None:
        x0, y0, x1, y1 = box
        painter.setPen(QPen(colour, 1.5, style))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(x0 - 3, y0 - 2, x1 - x0 + 6, y1 - y0 + 4), 3, 3)

    def _paint_hover(self, painter, accent: QColor) -> None:
        n, kind, what = self._hover
        colour = QColor(accent)
        colour.setAlpha(170)
        if kind in ("run", "para"):
            if rect := self._hovered_para():
                box = self._para_box(n, rect)
                self._outline(painter, box.adjusted(3, 2, -3, -2).getCoords(), colour,
                              Qt.PenStyle.DashLine)  # fmt: skip
                self._paint_grip(painter, self._grip(box), accent)
                return
            box = self._m(n).apply_rect(tuple(what["rect"]))
        elif what not in self.selection and (data := self._data(what)):
            box = self._quad(what, data).getCoords()
        else:
            return
        self._outline(painter, box, colour, Qt.PenStyle.DashLine)

    @staticmethod
    def _paint_grip(painter, r: QRectF, accent: QColor) -> None:
        """A round knob with arrows in four directions."""
        painter.setPen(QPen(QColor("#ffffff"), 1.5))
        painter.setBrush(accent)
        painter.drawEllipse(r.adjusted(1, 1, -1, -1))
        c, far, tip = r.center(), 6.0, 2.2
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            end = c + QPointF(dx, dy) * far
            painter.drawLine(c, end)
            for side in (1, -1):
                back = QPointF(-dx * tip - dy * side * tip, -dy * tip + dx * side * tip)
                painter.drawLine(end, end + back)

    def _paint_selected(self, painter, ref: Ref, data: dict, accent: QColor) -> None:
        nudge = self._nudge * zoom_to_scale(self.canvas.zoom)
        painter.setPen(QPen(accent, 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if data.get("type") not in ("line", "arrow"):
            painter.drawRect(self._quad(ref, data).translated(nudge))
        painter.setBrush(Qt.GlobalColor.white)
        half = QPointF(HANDLE / 2, HANDLE / 2)
        for p in self._handles(ref, data).values():
            painter.drawRoundedRect(QRectF(p + nudge - half, p + nudge + half), 2, 2)

    def _paint_boxes(self, painter, boxes: list[QRectF]) -> None:
        painter.setPen(QPen(QColor(theme.LIGHT.accent), 1.5, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for box in boxes:
            painter.drawRect(box)

    def _paint_outline_path(self, painter, path: QPainterPath) -> None:
        painter.setPen(QPen(QColor(theme.LIGHT.accent), 1.5, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def _shape_path(self, tool: str, a: QPointF, b: QPointF) -> QPainterPath:
        path, r = QPainterPath(), QRectF(a, b).normalized()
        if tool == "ellipse":
            path.addEllipse(r)
        elif tool in ("line", "arrow"):
            path.moveTo(a)
            path.lineTo(b)
            if tool == "arrow":
                angle = math.atan2(b.y() - a.y(), b.x() - a.x())
                size = max(6.0, self.style["width"] * 4) * zoom_to_scale(self.canvas.zoom)
                for turn in (2.72, -2.72):
                    path.moveTo(b)
                    path.lineTo(b + QPointF(math.cos(angle + turn), math.sin(angle + turn)) * size)
        else:
            path.addRect(r)
        return path

    @staticmethod
    def _paint_mark(painter, rect: QRectF) -> None:
        painter.fillRect(rect, QColor(0, 0, 0, 90))
        painter.setPen(QPen(QColor("#d0182a"), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

    def _paint_path(self, painter, path: QPainterPath, tool: str, style: dict) -> None:
        if tool == "redact":
            self._paint_mark(painter, path.boundingRect())
            return
        if tool not in (*SHAPES, "ink"):
            self._paint_boxes(painter, [path.boundingRect()])
            return
        pen = QPen(QColor(style["stroke"] or theme.LIGHT.accent),
                   max(1.0, style["width"] * zoom_to_scale(self.canvas.zoom)))  # fmt: skip
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setOpacity(style["opacity"])
        painter.setPen(pen)
        fill = style["fill"] if tool in ("rect", "ellipse") else None
        painter.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setOpacity(1)

    def _paint_drag(self, painter, drag: _Drag, accent: QColor) -> None:
        if drag.kind == "ink":
            self._paint_path(painter, _polyline(drag.stroke), "ink", self.style)
        elif not drag.moved:
            return
        elif drag.kind == "draw":
            path = self._shape_path(self.tool, drag.start, drag.pos)
            self._paint_path(painter, path, self.tool, self.style)
        elif drag.kind in ("marquee", "area"):
            area = QRectF(drag.start, drag.pos).normalized()
            tint = QColor(accent)
            tint.setAlpha(30)
            painter.fillRect(area, tint)
            self._paint_boxes(painter, [area])
        elif drag.kind == "para":
            r = self._para_box(drag.page, drag.rect)
            self._paint_lifted(painter, r, r.translated(drag.pos - drag.start))
        elif drag.kind == "move":
            for ref, data in self.selected():
                if ref.kind != "annot" or data["movable"]:
                    r = self._quad(ref, data)
                    self._paint_lifted(painter, r, r.translated(drag.pos - drag.start))
        elif chosen := self.selected():
            ref, data = chosen[0]
            if drag.handle in ("p0", "p1"):
                ends = self._line_ends(drag, ref, data)
                self._paint_outline_path(painter, self._shape_path(data["type"], *ends))
            else:
                new = self._resized(drag, ref, data)
                self._paint_lifted(painter, self._quad(ref, data), new)

    def _paint_lifted(self, painter, old: QRectF, new: QRectF) -> None:
        """What is being dragged, taken from what is already rendered."""
        if picture := self.canvas.snapshot(old):
            painter.setOpacity(0.75)
            painter.drawPixmap(new, picture, QRectF(picture.rect()))
            painter.setOpacity(1)
        self._paint_boxes(painter, [new])


def _polyline(points: list[QPointF]) -> QPainterPath:
    path = QPainterPath(points[0])
    for p in points[1:] or [points[0] + QPointF(0.1, 0)]:
        path.lineTo(p)
    return path
