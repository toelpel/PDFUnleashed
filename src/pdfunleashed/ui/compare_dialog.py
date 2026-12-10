"""Two versions of a document side by side, with what is different."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import IconButton, label
from .dialogs import _Form
from .document_view import DocumentView
from .icons import icon
from .previews import PageView

ROLE = Qt.ItemDataRole.UserRole
TIMEOUT_MS = 600_000
ZOOMS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)  # of the size at which a page fits
OLD, NEW, LOOK = QColor(200, 30, 40), QColor(10, 130, 70), QColor(200, 120, 0)
MAX_TEXT = 60


def tr(text: str) -> str:
    return QCoreApplication.translate("Compare", text)


class ChooseDialog(_Form):
    """Which two documents; ``paths()`` is the old and the new one."""

    def __init__(self, parent: QWidget, views: list[DocumentView], current: DocumentView):
        super().__init__(parent, tr("Dokumente vergleichen"), tr("Vergleichen"))
        self.setMinimumWidth(480)
        paths = [v.path for v in views]
        others = [p for p in paths if p != current.path]
        self.old = self.row(tr("Alte Fassung:"), self._box(paths))
        self.new = self.row(tr("Neue Fassung:"), self._box(paths))
        swap = QPushButton(tr("Vertauschen"))
        swap.clicked.connect(self._swap)
        self.form.addRow("", swap)
        older = others[0] if others else None
        newer = current.path
        if older and older.exists() and newer.exists() and (
            older.stat().st_mtime > newer.stat().st_mtime
        ):  # fmt: skip
            older, newer = newer, older
        for box, path in ((self.old, older), (self.new, newer)):
            self._choose(box, path)
            box.activated.connect(lambda _i, box=box: self._activated(box))
            box.currentIndexChanged.connect(self._sync)
        self._sync()

    @staticmethod
    def _box(paths: list[Path]) -> QComboBox:
        box = QComboBox()
        for path in paths:
            box.addItem(path.name, path)
            box.setItemData(box.count() - 1, str(path), Qt.ItemDataRole.ToolTipRole)
        box.addItem(tr("Andere Datei …"), None)
        return box

    @staticmethod
    def _choose(box: QComboBox, path: Path | None) -> None:
        # ``findData`` does not compare Python objects.
        at = next((i for i in range(box.count()) if path and box.itemData(i) == path), -1)
        box.setCurrentIndex(at)

    def _activated(self, box: QComboBox) -> None:
        if box.currentData() is not None:
            return
        start = self.new.currentData() or self.old.currentData()
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Datei wählen"), str(start.parent) if start else "", "PDF-Dateien (*.pdf)"
        )
        if name:
            path = Path(name).resolve()
            for b in (self.old, self.new):
                if path not in [b.itemData(i) for i in range(b.count())]:
                    b.insertItem(b.count() - 1, path.name, path)
        self._choose(box, path if name else None)

    def _swap(self) -> None:
        old, new = self.paths()
        self._choose(self.old, new)
        self._choose(self.new, old)

    def _sync(self, *_args) -> None:
        old, new = self.paths()
        self.ok.setEnabled(bool(old and new and old != new))

    def paths(self) -> tuple[Path | None, Path | None]:
        return self.old.currentData(), self.new.currentData()


class _Sheet(PageView):
    """One of the two pages with its differences."""

    def __init__(self, view: DocumentView, side: str):
        super().__init__(view._worker, view.session, view.model.pages, 0)
        self.setMinimumSize(10, 10)
        self.side = side
        self.marks: list[dict] = []
        self.current: dict | None = None

    def set_marks(self, marks: list[dict], current: dict | None) -> None:
        self.marks, self.current = marks, current
        self.update()

    def rect_of(self, mark: dict) -> QRectF | None:
        rects = [self._placed(r) for r in mark[self.side]]
        return (
            QRectF(min(r.left() for r in rects), min(r.top() for r in rects), 1, 1)
            if rects
            else None
        )

    def _placed(self, r: list[float]) -> QRectF:
        page, (w, h) = self.page_rect(), self.page_size()
        sx, sy = page.width() / w, page.height() / h
        return QRectF(page.x() + r[0] * sx, page.y() + r[1] * sy, (r[2] - r[0]) * sx,
                      (r[3] - r[1]) * sy)  # fmt: skip

    def paint_over(self, painter: QPainter) -> None:
        for mark in self.marks:
            base = LOOK if mark["kind"] == "look" else OLD if self.side == "a" else NEW
            here = mark is self.current
            for r in mark[self.side]:
                box = self._placed(r).adjusted(-1, -1, 1, 1)
                tint = QColor(base)
                tint.setAlpha(80 if here else 40)
                if mark["kind"] == "text":
                    painter.fillRect(box, tint)
                painter.setPen(QPen(base, 2.5 if here else 1))
                if mark["kind"] == "look" or here:
                    painter.drawRect(box)
                if mark["kind"] == "text":  # not by colour alone
                    y = box.center().y() if self.side == "a" else box.bottom()
                    painter.drawLine(box.left(), y, box.right(), y)


class _Side(QWidget):
    """A page that can be zoomed and scrolled."""

    def __init__(self, view: DocumentView, side: str, title: str):
        super().__init__()
        self.sheet = _Sheet(view, side)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.sheet)
        self.scroll.viewport().installEventFilter(self)
        self._none = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self._none.setText(
            tr("Diese Seite gibt es nur in der neuen Fassung.") if side == "a"
            else tr("Diese Seite gibt es nur in der alten Fassung.")
        )  # fmt: skip
        self.stack = QStackedWidget()
        self.stack.addWidget(self.scroll)
        self.stack.addWidget(self._none)
        self._head = label("", "heading")
        self._head.setToolTip(str(view.path))
        self._title = f"{title}: {view.path.name}"
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._head)
        box.addWidget(self.stack, 1)
        self._zoom = 1.0

    def show_page(self, n: int | None) -> None:
        where = tr("Seite {0}").format(n + 1) if n is not None else "–"
        self._head.setText(f"{self._title} · {where}")
        self.stack.setCurrentIndex(0 if n is not None else 1)
        if n is not None and n != self.sheet.page:
            self.sheet.set_page(n)
            self._fit()

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        self._fit()

    def _fit(self) -> None:
        room = self.scroll.viewport().size()
        w, h = self.sheet.page_size()
        width = room.width() - 28
        if self._zoom == 1.0:
            width = min(width, (room.height() - 28) * w / h)
        width *= self._zoom
        self.sheet.resize(
            max(room.width(), round(width) + 28), max(room.height(), round(width * h / w) + 28)
        )

    def eventFilter(self, _source, event) -> bool:
        if event.type() == QEvent.Type.Resize:
            self._fit()
        return False


class CompareDialog(QDialog):
    def __init__(self, parent: QWidget, old: DocumentView, new: DocumentView):
        super().__init__(parent)
        self.setWindowTitle(tr("Dokumente vergleichen"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self._worker, self._views = old._worker, (old, new)
        self._pairs: list[list[int | None]] = []
        self._found: dict[int, list[dict]] = {}  # number of the pair -> its differences
        self._shown = -1
        self.sides = (_Side(old, "a", tr("Alt")), _Side(new, "b", tr("Neu")))
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setAccessibleName(tr("Unterschiede"))
        self.list.setObjectName("doubts")
        self.list.currentItemChanged.connect(lambda item, _old: self._open(item))
        self.state = label(tr("Wird verglichen …"), "secondary")
        self.state.setWordWrap(True)
        self._prev = IconButton(
            icon_=icon("chevron-up"), label=tr("Vorheriger Unterschied (Shift+F3)")
        )
        self._next = IconButton(icon_=icon("chevron-down"), label=tr("Nächster Unterschied (F3)"))
        self._out = IconButton(icon_=icon("zoom-out"), label=tr("Verkleinern (Ctrl+-)"))
        self._in = IconButton(icon_=icon("zoom-in"), label=tr("Vergrössern (Ctrl++)"))
        self._prev.clicked.connect(lambda: self.step(-1))
        self._next.clicked.connect(lambda: self.step(1))
        self._out.clicked.connect(lambda: self.zoom(-1))
        self._in.clicked.connect(lambda: self.zoom(1))
        for keys, fn in (
            ("F3", lambda: self.step(1)), ("Shift+F3", lambda: self.step(-1)),
            ("Ctrl++", lambda: self.zoom(1)), ("Ctrl+=", lambda: self.zoom(1)),
            ("Ctrl+-", lambda: self.zoom(-1)),
        ):  # fmt: skip
            QShortcut(QKeySequence(keys), self, fn)
        close = QPushButton(tr("Schliessen"))
        close.clicked.connect(self.accept)

        row = QHBoxLayout()
        row.addWidget(label(tr("Unterschiede"), "heading"), 1)
        for w in (self._prev, self._next, self._out, self._in):
            row.addWidget(w)
        column = QVBoxLayout()
        column.addLayout(row)
        column.addWidget(self.state)
        column.addWidget(self.list, 1)
        column.addWidget(self._legend())
        column.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        panel = QWidget()
        panel.setFixedWidth(300)
        column.setContentsMargins(0, 0, 0, 0)
        panel.setLayout(column)
        box = QHBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        for side in self.sides:
            box.addWidget(side, 1)
        box.addWidget(panel)
        self._link()
        self._zoom = 0
        self.finished.connect(self._release)
        self._sync()
        self.resize(parent.size() * 0.95)
        self._worker.request(
            "compare", {"a": old.session, "b": new.session}, self._paired, self._failed,
            priority=2, group=self, timeout_ms=TIMEOUT_MS,
        )  # fmt: skip

    @staticmethod
    def _legend() -> QWidget:
        out = QWidget()
        grid = QGridLayout(out)
        grid.setContentsMargins(0, 0, 0, 0)
        for k, (colour, text) in enumerate((
            (OLD, tr("Entfernt")), (NEW, tr("Neu")), (LOOK, tr("Sieht anders aus")),
        )):  # fmt: skip
            chip = QLabel()
            chip.setFixedSize(14, 14)
            chip.setStyleSheet(f"background: {colour.name()}; border-radius: 3px;")
            grid.addWidget(chip, k, 0)
            grid.addWidget(label(text, "secondary"), k, 1)
        grid.setColumnStretch(1, 1)
        return out

    def _link(self) -> None:
        """Scrolling one side scrolls the other one."""
        for name in ("verticalScrollBar", "horizontalScrollBar"):
            a, b = (getattr(s.scroll, name)() for s in self.sides)
            for one, other in ((a, b), (b, a)):
                one.valueChanged.connect(
                    lambda v, one=one, other=other: other.setValue(
                        round(v * other.maximum() / one.maximum()) if one.maximum() else 0
                    )
                )

    # ------------------------------------------------------------ comparing
    def _paired(self, pairs: list, _payload) -> None:
        self._pairs = pairs
        self._show(0)
        self._compare(0)

    def _failed(self, _code: str, message: str) -> None:
        self.state.setText(message)

    def _compare(self, at: int) -> None:
        if at == len(self._pairs):
            self._finish()
            return
        self.state.setText(
            tr("Seite {0} von {1} wird verglichen …").format(at + 1, len(self._pairs))
        )
        pages = self._pairs[at]
        if None in pages:
            self._add(at, [])
            self._compare_soon(at + 1)
            return

        def done(found: list, _payload) -> None:
            self._add(at, found)
            self._compare_soon(at + 1)

        a, b = self._views
        self._worker.request(
            "compare_pair", {"a": a.session, "b": b.session, "pages": pages}, done, self._failed,
            priority=3, group=self, timeout_ms=60_000,
        )  # fmt: skip

    def _compare_soon(self, at: int) -> None:
        QTimer.singleShot(0, self, lambda: self._compare(at))  # never deeper and deeper

    def _add(self, at: int, found: list[dict]) -> None:
        self._found[at] = found
        a, b = self._pairs[at]
        page = tr("Seite {0}").format((b if b is not None else a) + 1)
        if a is None:
            self._entry(at, None, tr("{0} ist neu").format(page))
        elif b is None:
            self._entry(at, None, tr("{0} (alt) wurde entfernt").format(page))
        for mark in found:
            self._entry(at, mark, f"{page}: {_describe(mark)}")
        if at == self._shown:
            self._show(at)
        if self.list.count() and not self.list.currentItem():
            self.list.setCurrentRow(0)
        self._sync()

    def _entry(self, at: int, mark: dict | None, text: str) -> None:
        item = QListWidgetItem(text)
        item.setData(ROLE, (at, mark))
        self.list.addItem(item)

    def _finish(self) -> None:
        n = self.list.count()
        if n == 0:
            text = tr("Keine Unterschiede gefunden.")
        else:
            text = tr("1 Unterschied") if n == 1 else tr("{0} Unterschiede").format(n)
        self.state.setText(text)

    # ------------------------------------------------------------ showing
    def _show(self, at: int, current: dict | None = None) -> None:
        if not 0 <= at < len(self._pairs):
            return
        self._shown = at
        for side, page in zip(self.sides, self._pairs[at], strict=True):
            side.show_page(page)
            side.sheet.set_marks(self._found.get(at, []), current)

    def _open(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        at, mark = item.data(ROLE)
        # What the list gives back is a copy.
        found = self._found.get(at, [])
        mark = next((m for m in found if m == mark), None)
        self._show(at, mark)
        for side in self.sides if mark else ():
            if side.stack.currentIndex() == 0 and (r := side.sheet.rect_of(mark)):
                side.scroll.ensureVisible(round(r.x()), round(r.y()), 80, 120)
                break
        self._sync()

    def step(self, by: int) -> None:
        row = self.list.currentRow() + by
        if 0 <= row < self.list.count():
            self.list.setCurrentRow(row)

    def zoom(self, by: int) -> None:
        self._zoom = max(0, min(len(ZOOMS) - 1, self._zoom + by))
        for side in self.sides:
            side.set_zoom(ZOOMS[self._zoom])
        self._sync()

    def _sync(self) -> None:
        row = self.list.currentRow()
        self._prev.setEnabled(row > 0)
        self._next.setEnabled(row < self.list.count() - 1)
        self._out.setEnabled(self._zoom > 0)
        self._in.setEnabled(self._zoom < len(ZOOMS) - 1)

    def _release(self) -> None:
        self._worker.cancel(self)
        for side in self.sides:
            side.sheet.release()


def _describe(mark: dict) -> str:
    def short(text: str) -> str:
        return text if len(text) <= MAX_TEXT else text[:MAX_TEXT].rstrip() + " …"

    old, new = short(mark["old"]), short(mark["new"])
    if mark["kind"] == "look":
        return tr("Sieht anders aus")
    if not old:
        return tr("«{0}» ist neu").format(new)
    if not new:
        return tr("«{0}» wurde entfernt").format(old)
    return tr("«{0}» wurde zu «{1}»").format(old, new)
