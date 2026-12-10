"""Find bar of one document: searches page by page in the worker and steps through the hits."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QToolButton, QWidget

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .actions import ActionRegistry
from .canvas import PageCanvas
from .components import IconButton
from .icons import icon

CHUNK = 8  # pages per request, so that rendering gets its turn in between


class SearchBar(QWidget):
    closed = Signal()

    def __init__(
        self, worker: WorkerClient, session: str, canvas: PageCanvas, actions: ActionRegistry
    ):
        super().__init__()
        self._worker, self._session, self._canvas = worker, session, canvas
        self._hits: list[tuple[int, int]] = []  # (page, number on that page)
        self._areas: dict[int, list[list]] = {}
        self._current = -1
        self._next_page = 0
        self._start_page = 0
        self.setObjectName("toolRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.field = QLineEdit()
        self.field.setPlaceholderText(self.tr("Im Dokument suchen"))
        self.field.setAccessibleName(self.tr("Suchbegriff"))
        self.field.setClearButtonEnabled(True)
        self.field.setMaximumWidth(320)
        self.case = self._toggle(self.tr("Gross-/Kleinschreibung"))
        self.words = self._toggle(self.tr("Ganze Wörter"))
        self.count = QLabel()
        self.count.setMinimumWidth(110)
        close = IconButton(icon_=icon("x"), label=self.tr("Suche schliessen"))
        close.clicked.connect(self.close_search)
        row = QHBoxLayout(self)
        row.setContentsMargins(theme.SPACE_M, theme.SPACE_XS, theme.SPACE_S, theme.SPACE_XS)
        row.setSpacing(theme.SPACE_XS)
        row.addWidget(self.field, 1)
        for name in ("find_prev", "find_next"):
            row.addWidget(IconButton(actions[name]))
        row.addWidget(self.count)
        row.addWidget(self.case)
        row.addWidget(self.words)
        row.addStretch()
        row.addWidget(close)
        self._typing = QTimer(self, singleShot=True, interval=250)
        self._typing.timeout.connect(self.restart)
        self.field.textChanged.connect(lambda _t: self._typing.start())
        self.hide()

    def _toggle(self, text: str) -> QToolButton:
        button = QToolButton(text=text, checkable=True)
        button.setProperty("role", "text")
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.toggled.connect(lambda _on: self.restart())
        return button

    @property
    def _group(self) -> str:
        return f"search:{self._session}"

    def open_search(self) -> None:
        self.show()
        selected = self._canvas.selected_text()
        if selected and "\n" not in selected:
            self.field.setText(selected)
        self.field.setFocus()
        self.field.selectAll()
        if self.field.text():
            self.restart()

    def close_search(self) -> None:
        self._typing.stop()
        self._worker.cancel(self._group)
        self._clear()
        self.hide()
        self.closed.emit()

    def _clear(self) -> None:
        self._hits, self._areas, self._current = [], {}, -1
        self._canvas.set_hits({})
        self.count.clear()

    def restart(self) -> None:
        """Search again, e.g. because the query or the pages changed."""
        self._typing.stop()
        self._worker.cancel(self._group)
        self._clear()
        if self.isHidden() or not self.field.text().strip():
            return
        self._next_page = 0
        self._start_page = self._canvas.current_page
        self._search_on()

    def _search_on(self) -> None:
        count = self._canvas.page_count
        if self._next_page >= count:
            if self._current < 0 and self._hits:
                self._show(0)
            self._update_count(done=True)
            return
        pages = list(range(self._next_page, min(self._next_page + CHUNK, count)))
        self._next_page += CHUNK
        self._worker.request(
            "search",
            {
                "session": self._session,
                "query": self.field.text(),
                "pages": pages,
                "case": self.case.isChecked(),
                "words": self.words.isChecked(),
            },
            lambda found, _: self._found(found),
            lambda _code, message: self.count.setText(message),
            priority=6,
            group=self._group,
        )

    def _found(self, found: list) -> None:
        for page, areas in found:
            self._areas[page] = areas
            self._hits += [(page, i) for i in range(len(areas))]
        first = next((i for i, h in enumerate(self._hits) if h[0] >= self._start_page), None)
        if self._current < 0 and first is not None:
            self._show(first)
        else:
            self._mark()
        self._update_count(done=False)
        self._search_on()

    def _show(self, i: int) -> None:
        self._current = i
        page, number = self._hits[i]
        self._mark()
        self._canvas.show_area(page, self._areas[page][number][0])

    def _mark(self) -> None:
        current = self._hits[self._current] if self._current >= 0 else None
        self._canvas.set_hits(self._areas, current)

    def step(self, direction: int) -> None:
        if self.isHidden():
            self.open_search()
        elif self._hits:
            self._show((self._current + direction) % len(self._hits))
            self._update_count(done=self._next_page >= self._canvas.page_count)

    def _update_count(self, *, done: bool) -> None:
        n = len(self._hits)
        if n:
            text = self.tr("{0} von {1}").format(self._current + 1, n) if self._current >= 0 else ""
            self.count.setText(text + ("" if done else " …"))
        else:
            self.count.setText(self.tr("Keine Treffer") if done else self.tr("Suche …"))

    def keyPressEvent(self, event) -> None:
        match event.key():
            case Qt.Key.Key_Escape:
                self.close_search()
            case Qt.Key.Key_Return | Qt.Key.Key_Enter:
                if self._typing.isActive():
                    self.restart()
                else:
                    shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                    self.step(-1 if shift else 1)
            case _:
                super().keyPressEvent(event)
