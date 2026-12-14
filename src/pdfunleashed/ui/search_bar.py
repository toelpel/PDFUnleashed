"""Find bar of one document: searches page by page in the worker and steps through the hits."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .actions import ActionRegistry
from .canvas import PageCanvas
from .components import IconButton
from .icons import icon

CHUNK = 8  # pages per request, so that rendering gets its turn in between


class SearchBar(QWidget):
    closed = Signal()
    change_wanted = Signal(int, dict)  # page, what to replace on it
    replace_all = Signal(str, str, bool, bool)  # query, replacement, case, whole words

    def __init__(
        self, worker: WorkerClient, session: str, canvas: PageCanvas, actions: ActionRegistry
    ):
        super().__init__()
        self._worker, self._session, self._canvas = worker, session, canvas
        self._hits: list[tuple[int, int]] = []  # (page, number on that page)
        self._areas: dict[int, list[list]] = {}
        self._current = -1
        self._next_page = 0
        self._start = (0, 0)
        self.setObjectName("toolRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.field = QLineEdit()
        self.field.setPlaceholderText(self.tr("Im Dokument suchen"))
        self.field.setAccessibleName(self.tr("Suchbegriff"))
        self.field.setClearButtonEnabled(True)
        self.field.setMaximumWidth(320)
        self.case = self._toggle(self.tr("Gross-/Kleinschreibung"))
        self.words = self._toggle(self.tr("Ganze Wörter"))
        for button in (self.case, self.words):
            button.toggled.connect(lambda _on: self.restart())
        self.count = QLabel()
        self.count.setMinimumWidth(110)
        close = IconButton(icon_=icon("x"), label=self.tr("Suche schliessen"))
        close.clicked.connect(self.close_search)
        box = QVBoxLayout(self)
        box.setContentsMargins(theme.SPACE_M, theme.SPACE_XS, theme.SPACE_S, theme.SPACE_XS)
        box.setSpacing(theme.SPACE_XS)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE_XS)
        box.addLayout(row)
        row.addWidget(self.field, 1)
        for name in ("find_prev", "find_next"):
            row.addWidget(IconButton(actions[name]))
        row.addWidget(self.count)
        row.addWidget(self.case)
        row.addWidget(self.words)
        self.more = self._toggle(self.tr("Ersetzen"))
        self.more.toggled.connect(self._show_replace)
        row.addWidget(self.more)
        self.meaning = self._toggle(self.tr("Nach Bedeutung"))
        self.meaning.setToolTip(self.tr(
            "Findet Stellen, die dasselbe meinen, auch mit anderen Worten oder in einer anderen "
            "Sprache. Die KI läuft dafür auf diesem Computer."))  # fmt: skip
        self.meaning.toggled.connect(self._by_meaning)
        self.meaning.hide()
        row.addWidget(self.meaning)
        self._meanings = None  # a MeaningSearch, once the window gives one
        self._offer: Callable[[], bool] = lambda: False
        self._pages: Callable[[], list[dict]] = list
        row.addStretch()
        row.addWidget(close)
        box.addWidget(self._build_replace())
        self._resume: tuple[int, int] | None = None  # where to go on after a replacement
        self._typing = QTimer(self, singleShot=True, interval=250)
        self._typing.timeout.connect(self.restart)
        self.field.textChanged.connect(lambda _t: self._typing.start())
        self.hide()

    # ------------------------------------------------------------ by meaning
    def use_ai(self, meanings, offer: Callable[[], bool], pages: Callable[[], list[dict]]) -> None:
        """Offer the search by meaning: ``offer()`` makes sure the model is here."""
        self._meanings, self._offer, self._pages = meanings, offer, pages
        self.meaning.show()

    def _by_meaning(self, on: bool) -> None:
        if on and not self._offer():
            self.meaning.setChecked(False)
            return
        for button in (self.case, self.words, self.more):
            button.setVisible(not on)
        if on:
            self.more.setChecked(False)
        elif self._meanings:
            self._meanings.stop()
        self.field.setPlaceholderText(
            self.tr("Wonach suchen Sie? Zum Beispiel: Kündigungsfrist") if on
            else self.tr("Im Dokument suchen")
        )  # fmt: skip
        self._typing.setInterval(700 if on else 250)
        self.field.setFocus()
        self.restart()

    def _search_meaning(self) -> None:
        def moved(read: int, of: int) -> None:
            if of:
                self.count.setText(self.tr("Liest … {0} %").format(round(100 * read / of)))
            else:
                self.count.setText(self.tr("Suche …"))

        def done(found: list) -> None:
            for page, rects, _text, _score in found:
                self._areas.setdefault(page, []).append(rects)
                self._hits.append((page, len(self._areas[page]) - 1))
            self._next_page = self._canvas.page_count
            if self._hits:
                self._show(0)
            self._update_count(done=True)

        self._meanings.search(self.field.text().strip(), self._pages(), moved, done,
                              self.count.setText)  # fmt: skip

    def _toggle(self, text: str) -> QToolButton:
        button = QToolButton(text=text, checkable=True)
        button.setProperty("role", "text")
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        return button

    # ------------------------------------------------------------ replacing
    def _build_replace(self) -> QWidget:
        self._replacing = QWidget()
        row = QHBoxLayout(self._replacing)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACE_XS)
        self.replacement = QLineEdit()
        self.replacement.setPlaceholderText(self.tr("Ersetzen durch"))
        self.replacement.setAccessibleName(self.tr("Ersetzen durch"))
        self.replacement.setMaximumWidth(320)
        self.one = QPushButton(self.tr("Ersetzen"))
        self.every = QPushButton(self.tr("Alle …"))
        self.fill = QPushButton(self.tr("Fehlende Zeichen ergänzen"))
        self.fill.hide()
        self.problem = QLabel(wordWrap=True)
        self.problem.setProperty("role", "error")
        self.one.clicked.connect(lambda: self._replace_one())
        self.fill.clicked.connect(lambda: self._replace_one(substitute=True))
        self.every.clicked.connect(
            lambda: self.replace_all.emit(
                self.field.text(), self.replacement.text(),
                self.case.isChecked(), self.words.isChecked(),
            )
        )  # fmt: skip
        self.replacement.textEdited.connect(lambda _t: self._clear_problem())
        row.addWidget(self.replacement, 1)
        for widget in (self.one, self.every, self.fill):
            row.addWidget(widget)
        row.addWidget(self.problem, 1)
        self._replacing.hide()
        return self._replacing

    def _show_replace(self, on: bool) -> None:
        self._replacing.setVisible(on)
        if on:
            (self.replacement if self.field.text() else self.field).setFocus()

    def _clear_problem(self) -> None:
        self.problem.clear()
        self.problem.setToolTip("")
        self.fill.hide()

    def _replace_one(self, *, substitute: bool = False) -> None:
        """Replace the current hit if that is possible, and go to the next one."""
        self._clear_problem()
        if self._current < 0:
            self.step(1)
            return
        page, number = self._hits[self._current]
        group = f"replace:{self._session}"
        self._worker.cancel(group)

        def wrong(code: str, message: str) -> None:
            self.problem.setText(message)
            self.problem.setToolTip(message)
            self.fill.setVisible(code == "font" and not substitute)

        def found(result: list, _payload) -> None:
            if not result or number >= len(result[0][1]):
                self.restart()
                return
            hit = {k: result[0][1][number][k] for k in ("x", "y", "text")}
            args = {"hits": [hit], "replacement": self.replacement.text(),
                    "substitute": substitute}  # fmt: skip

            def fits(_info, _data) -> None:
                again = self.field.text().casefold() in self.replacement.text().casefold()
                self._resume = page, number + again
                self.change_wanted.emit(page, args)

            self._worker.request(
                "preview",
                {"session": self._session, "page": page, "action": "replace", "args": args,
                 "scale": 0.05},
                fits, wrong, priority=2, group=group,
            )  # fmt: skip

        self._worker.request(
            "hits",
            {"session": self._session, "query": self.field.text(), "pages": [page],
             "case": self.case.isChecked(), "words": self.words.isChecked()},
            found, wrong, priority=2, group=group,
        )  # fmt: skip

    @property
    def _group(self) -> str:
        return f"search:{self._session}"

    def open_search(self, *, replace: bool = False) -> None:
        self.show()
        if replace:
            self.more.setChecked(True)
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
        self._worker.cancel(f"replace:{self._session}")
        if self._meanings:
            self._meanings.stop()
        self._clear()
        self._clear_problem()
        self.more.setChecked(False)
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
        if self._meanings:
            self._meanings.stop()
        self._clear()
        if self.isHidden() or not self.field.text().strip():
            return
        if self.meaning.isChecked():
            self._search_meaning()
            return
        self._next_page = 0
        self._start = self._resume or (self._canvas.current_page, 0)
        self._resume = None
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
        first = next((i for i, h in enumerate(self._hits) if h >= self._start), None)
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
                if self.replacement.hasFocus():
                    self._replace_one()
                elif self._typing.isActive():
                    self.restart()
                else:
                    shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                    self.step(-1 if shift else 1)
            case _:
                super().keyPressEvent(event)
