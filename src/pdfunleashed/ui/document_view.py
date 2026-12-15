"""One open document: page canvas, sidebar, page organiser, search, and its editing state."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure.worker.client import WorkerClient, worker_text

from . import dialogs, theme
from .actions import ActionRegistry
from .canvas import PageCanvas
from .components import label
from .edit_layer import Ref
from .object_panel import ObjectPanel
from .ocr_review import OcrReview
from .pages import PageList, PageModel
from .recognition import Recognition
from .search_bar import SearchBar
from .side_panel import ATTACHMENTS, COMMENTS, SidePanel
from .style_bar import AreaBubble, SelectionBubble, StyleBar

_session_ids = itertools.count(1)
CHANGE_TIMEOUT_MS = 600_000
SAVE_TIMEOUT_MS = 600_000

_SAID = ("undo", "redo", "blocked", "unfillable")  # texts of the worker that are shown


class Organizer(QWidget):
    """The page grid (reference: mockup 05); its commands are on the ribbon."""

    def __init__(self, pages: PageList):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout(hint := QWidget(objectName="toolRow"))
        hint.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row.setContentsMargins(theme.SPACE_M, theme.SPACE_XS, theme.SPACE_M, theme.SPACE_XS)
        row.addWidget(label(self.tr("Seiten mit der Maus an ihren neuen Platz ziehen. "
                                    "Doppelklick öffnet eine Seite."), "secondary"))  # fmt: skip
        row.addStretch()
        box.setSpacing(0)
        box.addWidget(hint)
        box.addWidget(pages, 1)


class DocumentView(QWidget):
    """``session`` identifies the document in the worker, ``folder`` holds its working copy."""

    changed = Signal()  # anything the window shows about this document
    still_marked = Signal()  # saved, with places that are only marked for blacking out
    failed = Signal(str, str)  # error code, message
    notice = Signal(str)

    def __init__(
        self,
        worker: WorkerClient,
        actions: ActionRegistry,
        path: Path,
        folder: Path,
        recogniser: Callable[[], WorkerClient],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._worker = worker
        self.path, self.folder = path, folder
        self.session = f"s{next(_session_ids)}"
        self.password: str | None = None  # kept in memory only, to reopen after a worker crash
        self._waiting: list[Callable[[], None]] = []
        self.state: dict = {"dirty": False, "undo": None, "redo": None, "blocked": None, "unfillable": None, "form": False,
                            "signed": False, "printable": True}  # fmt: skip
        self.signature_confirmed = False
        self.scanned = False  # only pictures so far
        self.busy = ""  # what is being done right now, empty if nothing
        self.assistant = None  # questions about the document, given by the window

        self.canvas = PageCanvas(worker, self.session)
        self.model = PageModel(self)
        self.thumbs = PageList(worker, self.session, self.model, grid=False)
        self.grid = PageList(worker, self.session, self.model, grid=True)
        self.search = SearchBar(worker, self.session, self.canvas, actions)
        self.side = SidePanel(self.thumbs)
        self.organizer = Organizer(self.grid)

        reader = QWidget()
        box = QVBoxLayout(reader)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self.search)
        row = QHBoxLayout()
        row.setSpacing(0)
        row.addWidget(self.canvas, 1)
        box.addLayout(row, 1)
        self.layer = self.canvas.layer
        self.panel = ObjectPanel(self.layer)
        self.panel.hide()
        row.addWidget(self.panel)
        self.style_bar = StyleBar(self.layer, actions)
        box.insertWidget(0, self.style_bar)
        self.bubble = SelectionBubble(self.canvas, actions)
        self.area_bubble = AreaBubble(self.layer)
        self.layer.edit_requested.connect(
            lambda page, action, args, then: self.edit(page, action, args, then)
        )
        self._moving: tuple | None = None  # text that is being moved
        self._edits: list[tuple] = []  # asked for while another change was running
        self._stack = QStackedWidget()
        self._stack.addWidget(reader)
        self._stack.addWidget(self.organizer)
        self.recognition = Recognition(worker, recogniser, self.session)
        self.recognition.setParent(self)
        self.recognition.changed.connect(self.changed)
        self.review = OcrReview(worker, self.session, self.recognition, self.model)
        self._stack.addWidget(self.review)
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setHandleWidth(1)
        self._splitter.addWidget(self.side)
        self._splitter.addWidget(self._stack)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setCollapsible(1, False)
        self.side.setMinimumWidth(200)
        self._splitter.setSizes([210, 880])
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._splitter)
        self.setFocusProxy(self.canvas)

        self._sidebar = True
        self._back: list[tuple[str, float]] = []
        self._forward: list[tuple[str, float]] = []
        self.canvas.travel.connect(self.travel)
        self.canvas.page_changed.connect(self._page_changed)
        self.thumbs.activated_page.connect(self.jump)
        self.review.page_changed.connect(self._page_changed)
        self.review.page_changed.connect(self.changed)
        self.grid.doubleClicked.connect(lambda i: self._open_from_grid(i.row()))
        self.side.outline.target.connect(self.jump)
        self._outline: list[dict] = []
        self.side.outline.edited.connect(self._set_bookmarks)
        self.side.bookmarks.add_wanted.connect(self.add_bookmark)
        self.side.bookmarks.headings_wanted.connect(self.bookmark_headings)
        self.side.shown.connect(self._side_shown)
        comments = self.side.comments
        comments.chosen.connect(self._show_comment)
        comments.edit_wanted.connect(self._edit_comment)
        comments.delete_wanted.connect(
            lambda e: self.edit(e["page"], "remove", {"annots": [e["xref"]]})
        )
        self.search.closed.connect(self.canvas.setFocus)
        self.search.change_wanted.connect(self._replace_hit)
        for pages in (self.thumbs, self.grid):
            pages.selection_changed.connect(self.changed)
            pages.move_requested.connect(
                lambda chosen, before: self.change("move", pages=chosen, before=before)
            )
            pages.pages_dropped.connect(
                lambda source, chosen, at: self.change(
                    "session", source=source, pages=chosen, at=at
                )
            )

    # ------------------------------------------------------------ layout
    @property
    def organizing(self) -> bool:
        return self._stack.currentIndex() == 1

    @property
    def reviewing(self) -> bool:
        return self._stack.currentIndex() == 2

    @property
    def page(self) -> int:
        return self.review.page if self.reviewing else self.canvas.current_page

    def show_page(self, page: int) -> None:
        if self.reviewing:
            self.review.show_page(page)
        else:
            self.canvas.go_to_page(page)

    # Jumping somewhere can be taken back.
    def remember(self) -> None:
        place = self.canvas.place()
        if not self._back or self._back[-1] != place:
            self._back = [*self._back[-49:], place]
        self._forward.clear()
        self.changed.emit()

    def jump(self, page: int, y: float = 0.0) -> None:
        if self.reviewing:
            self.review.show_page(page)
        elif self.organizing:
            self.grid.select_pages([page])
        elif self.canvas.page_count:
            self.remember()
            self.canvas.go_to_page(page, y)

    def travel(self, step: int) -> None:
        source, other = (self._back, self._forward) if step < 0 else (self._forward, self._back)
        if self.organizing or self.reviewing:
            return
        here = self.canvas.place()
        while source:
            place = source.pop()
            if place != here and self.canvas.go_to_place(place):  # else its page is gone
                other.append(here)
                break
        self.changed.emit()

    @property
    def ways(self) -> tuple[bool, bool]:
        return bool(self._back), bool(self._forward)

    def set_reviewing(self, on: bool) -> None:
        if on == self.reviewing:
            return
        if on:
            self.set_organizing(False)
            page = self.canvas.current_page
            self._stack.setCurrentIndex(2)
            self.review.show_page(page)
            self.review.refresh()
        else:
            page = self.review.page
            self._stack.setCurrentIndex(0)
            self.canvas.go_to_page(page)
        self._show_side()
        self.changed.emit()

    def set_organizing(self, on: bool) -> None:
        if on == self.organizing:
            return
        self.set_reviewing(False)
        self._stack.setCurrentIndex(1 if on else 0)
        self._show_side()
        if on:
            self.grid.select_pages([self.canvas.current_page])
            self.grid.setFocus()
        else:
            chosen = self.grid.selected_pages()
            if chosen:
                self.canvas.go_to_page(chosen[0])
            self.canvas.setFocus()
        self.changed.emit()

    def _open_from_grid(self, page: int) -> None:
        self.grid.select_pages([page])
        self.set_organizing(False)

    def set_sidebar(self, on: bool) -> None:
        self._sidebar = on
        self._show_side()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._show_side()

    def _show_side(self) -> None:
        narrow = self.reviewing and self.width() < 900
        self.side.setVisible(self._sidebar and not narrow)

    # ------------------------------------------------------------ pages
    def target_pages(self) -> list[int]:
        """The pages that page commands act on."""
        pages = self.grid if self.organizing else self.thumbs
        chosen = pages.selected_pages() if self.organizing or self.side.isVisible() else []
        return chosen or ([] if self.organizing else [self.page])

    def shift_pages(self, step: int) -> None:
        (self.grid if self.organizing else self.thumbs).shift_pages(step)

    def insert_position(self) -> int:
        chosen = self.target_pages()
        return chosen[-1] + 1 if chosen else self.canvas.page_count

    def _page_changed(self, page: int) -> None:
        chosen = self.thumbs.selected_pages()
        if chosen != [page] and not (len(chosen) > 1 and self.thumbs.hasFocus()):
            self.thumbs.select_pages([page])

    def apply(self, result: dict) -> None:
        """Show the state the worker reported."""
        was_form = self.state.get("form") if self.state else None
        self.state = {k: worker_text(v) if k in _SAID and isinstance(v, str) else v
                      for k, v in result.items() if k not in ("pages", "select")}  # fmt: skip
        pages = result["pages"]
        if self._looks_only(pages):
            for widget in (self.thumbs, self.grid):
                widget.cancel()
            self.model.set_pages(pages)
            self.canvas.set_pages(pages)
            for widget in (self.thumbs, self.grid):
                widget.pages_changed()
            if self.search.isVisible():
                self.search.restart()
        elif pages != self.model.pages:
            for widget in (self.thumbs, self.grid):
                widget.cancel()
            self.model.set_pages(pages)
            self.canvas.set_pages(pages)
            for widget in (self.thumbs, self.grid):
                widget.pages_changed()
            select = result.get("select") or [self.canvas.current_page]
            self.grid.select_pages(select)
            if result.get("select") and not self.organizing:
                self.canvas.go_to_page(select[0])
            self.thumbs.select_pages([self.canvas.current_page])
            self.recognition.forget(pages)
            if self.reviewing:
                self.review.show_page(self.review.page)
            self.search.restart()
        if was_form is not None and was_form != self.state["form"]:
            self.canvas.forget_fields()
        self.side.set_editable(not self.state["blocked"])
        self._read_side()
        self.changed.emit()

    # ------------------------------------------------------------ bookmarks and comments
    def _read_side(self) -> None:
        group = f"outline:{self.session}"
        self._worker.cancel(group)

        def outline(entries, _payload) -> None:
            if entries != self._outline or not entries:
                self._outline = entries
                self.side.set_outline(entries)

        self._worker.request("outline", {"session": self.session}, outline, priority=8, group=group)
        if self.side.current == COMMENTS:
            self._worker.request(
                "comments", {"session": self.session},
                lambda found, _: self.side.comments.set_entries(found), priority=8, group=group,
            )  # fmt: skip

        if self.side.current == ATTACHMENTS:
            self._worker.request(
                "attachments", {"session": self.session},
                lambda found, _: self.side.attachments.set_entries(found), priority=8, group=group,
            )  # fmt: skip

    def _side_shown(self, n: int) -> None:
        if n in (COMMENTS, ATTACHMENTS):
            self._read_side()

    def _set_bookmarks(self, entries: list[dict]) -> None:
        if self.busy:
            self._outline = []  # show again what is really there
            self._read_side()
            return
        self.change("bookmarks", entries=entries)

    def add_bookmark(self) -> None:
        """For what is selected, else for the page."""
        page, y = self.page, 0.0
        title = self.tr("Seite {0}").format(page + 1)
        if areas := self.canvas.selected_areas():
            page, rects = areas[0]
            y = self.canvas.to_display(page).apply_rect(rects[0])[1]
            title = " ".join(self.canvas.selected_text().split())[:100]
        self.side.select(1)
        self.side.outline.add(title, page, y)

    def bookmark_headings(self) -> None:
        def found(entries, _payload) -> None:
            if not entries:
                self.notice.emit(self.tr("In diesem Dokument wurden keine Überschriften gefunden."))
            else:
                self.change("bookmarks", entries=entries)

        self._worker.request(
            "headings", {"session": self.session}, found, self._failed, priority=2,
            group=f"headings:{self.session}", timeout_ms=CHANGE_TIMEOUT_MS,
        )  # fmt: skip

    def _show_comment(self, e: dict) -> None:
        self.remember()
        self.canvas.show_area(e["page"], e["rect"])
        self.canvas.flash(e["page"], e["rect"])

    def _edit_comment(self, e: dict) -> None:
        self.canvas.show_area(e["page"], e["rect"])
        if not self.state["blocked"] and e["kind"] != "Redact":
            self.layer.edit_note(Ref(e["page"], "annot", e["xref"]), e)

    def _looks_only(self, pages: list[dict]) -> bool:
        """Only what pages show has changed, not which pages there are or how they lie."""
        old = self.model.pages
        shape = ("id", "w", "h", "rotation")
        return pages != old and [[p[k] for k in shape] for p in pages] == [
            [p[k] for k in shape] for p in old
        ]

    def release(self) -> None:
        """Cancel everything this view still wants from the worker."""
        self.search.close_search()
        self.review.release()
        self.canvas.release()
        self.thumbs.release()
        self.grid.release()
        self._worker.cancel(f"outline:{self.session}")
        self._worker.cancel(f"headings:{self.session}")
        self._worker.cancel(f"signatures:{self.session}")

    # ------------------------------------------------------------ changes
    def edit(self, page: int, action: str, args: dict, then=None) -> None:
        """Change what a page shows. Quick edits wait for each other instead of getting lost."""
        if self.busy:
            if len(self._edits) < 50:
                self._edits.append((page, action, args, then))
            return

        self._moving = (page, args, then) if action == "move_text" else None

        def done(result: dict) -> None:
            if then:
                then(result.get("made") or {})

        self.change("edit", page=page, action=action, args=args, then=done)

    def change(self, kind: str, *, then: Callable[[dict], None] | None = None,
               progress: Callable[[int], None] | None = None, **args) -> None:  # fmt: skip
        """Ask the worker for one change. Ignored while another one is running."""
        if self.busy:
            return
        if kind not in ("undo", "redo"):
            filling = kind == "edit" and args["action"] == "field"
            reason = self.state["unfillable" if filling else "blocked"]
            if reason:
                self._drop_edits()
                self.failed.emit("protected", reason)
                return
            if self.state["signed"] and not self.signature_confirmed:
                if not dialogs.confirm_signed(self):
                    self._drop_edits()
                    return
                self.signature_confirmed = True
        self._start(self.tr("Wird geändert …"))

        def done(result, _payload) -> None:
            self.busy = ""
            self.apply(result)
            if then:
                then(result)
            if self._edits and not self.busy:
                self.edit(*self._edits.pop(0))
            elif not self.busy:
                waiting, self._waiting = self._waiting, []
                for fn in waiting:
                    fn()

        self._worker.request(
            "change",
            {"session": self.session, "kind": kind, **args},
            done,
            self._failed,
            priority=1,
            timeout_ms=CHANGE_TIMEOUT_MS,
            progress=progress,
        )

    def _replace_hit(self, page: int, args: dict) -> None:
        pages = [[page, args.pop("hits")]]
        self.change("replace", pages=pages, **args)

    def save(self, target: Path, *, overwrite: bool, then: Callable[[], None] | None) -> None:
        if self.busy:
            return
        self._start(self.tr("Wird gespeichert …"))

        def done(result, _payload) -> None:
            self.busy = ""
            self.path = Path(result["path"])
            self.apply(result)
            if result["marked"]:
                self.still_marked.emit()
            if then:
                then()

        self._worker.request(
            "save",
            {"session": self.session, "path": str(target), "overwrite": overwrite},
            done,
            self._failed,
            priority=1,
            timeout_ms=SAVE_TIMEOUT_MS,
        )

    def _start(self, text: str) -> None:
        self.busy = text
        self.changed.emit()

    @property
    def typing(self) -> bool:
        """Whether an editor is open on the page."""
        return self.layer.editor is not None

    def settle(self, then: Callable[[], None]) -> None:
        """Continue once what is being typed belongs to the document."""
        if not self.layer.close_editor(apply=True):
            self.failed.emit(
                "typing", self.tr("Bitte zuerst die Textänderung übernehmen oder verwerfen.")
            )
        elif self.busy:
            self._waiting.append(then)
        else:
            then()

    def _drop_edits(self) -> None:
        self._waiting.clear()
        self._edits.clear()
        self.layer.drop_ghosts()

    def _failed(self, code: str, message: str) -> None:
        self.busy = ""
        self._drop_edits()
        self.changed.emit()
        if code == "unmovable" and self._moving and dialogs.confirm_box(self):
            page, args, then = self._moving
            self.edit(page, "move_text", {**args, "as_box": True}, then)
            return
        if code != "unmovable":
            self.failed.emit(code, message)
