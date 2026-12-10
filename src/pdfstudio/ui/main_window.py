"""Application shell: menus, command bar, document tabs, status bar (reference: mockup 02)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from pdfstudio.infrastructure.storage.sessions import Orphan, SessionStore
from pdfstudio.infrastructure.storage.settings import Settings
from pdfstudio.infrastructure.worker.client import WorkerClient

from . import dialogs, theme
from .actions import ActionRegistry
from .components import CommandBar, EmptyState, IconButton, MessageBar
from .document_view import DocumentView
from .icons import icon
from .pages import IMAGE_SUFFIXES, PageList, decode_pages, encode_pages
from .status_bar import StatusBar
from .theme import ThemeManager, ThemeMode

APP_NAME = "PDF Studio"
_PDF_FILTER = "PDF-Dateien (*.pdf)"
_PAGE_ACTIONS = (
    "rotate_left", "rotate_right", "duplicate", "delete_pages", "paste_pages",
    "insert_blank", "insert_pdf", "insert_images",
)  # fmt: skip


class MainWindow(QMainWindow):
    def __init__(
        self, worker: WorkerClient, themes: ThemeManager, store: SessionStore, settings: Settings
    ):
        super().__init__()
        self._worker, self._themes = worker, themes
        self.store, self._settings = store, settings
        self._quitting = False
        self._opening: set[Path] = set()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon("file-text", "accent"))
        self.resize(1280, 860)
        self.setMinimumSize(640, 480)
        self.setAcceptDrops(True)
        self.actions_ = ActionRegistry(self)
        self._build()
        self._build_menus()
        self._connect()
        a = self.actions_
        a["select"].setChecked(True)
        a["sidebar"].setChecked(settings["sidebar"])
        a["continuous"].setChecked(settings["continuous"])
        self._refresh_recent()
        self._sync()
        self.empty.setFocus()

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        a = self.actions_
        self.command_bar = CommandBar(self.tr("Befehle"), self)
        groups = (
            ("open", "save"),
            ("undo", "redo"),
            ("select", "hand"),
            ("fit_page", "fit_width"),
            ("find",),
            ("sidebar", "organize"),
        )
        for group in groups:
            for name in group:
                self.command_bar.add_command(a[name])
            if group is not groups[-1]:
                self.command_bar.addSeparator()
        self.addToolBar(self.command_bar)

        self.tabs = QTabBar()
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setChangeCurrentOnDrag(True)  # drag pages onto a tab to reach its pages
        self.tabs.setAccessibleName(self.tr("Geöffnete Dokumente"))
        self._tab_row = QWidget(objectName="tabRow")
        self._tab_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        row = QHBoxLayout(self._tab_row)
        row.setContentsMargins(theme.SPACE_S, theme.SPACE_XS, theme.SPACE_S, 0)
        row.setSpacing(theme.SPACE_XS)
        row.addWidget(self.tabs)
        add = IconButton(icon_=icon("plus"), label=self.tr("Weiteres PDF öffnen"))
        add.clicked.connect(self.open_dialog)
        row.addWidget(add)
        row.addStretch()

        self.message = MessageBar()
        self.empty = EmptyState()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.status = StatusBar(a)

        shell = QWidget(objectName="shell")
        box = QVBoxLayout(shell)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        for w, stretch in (
            (self._tab_row, 0),
            (self.message, 0),
            (self.stack, 1),
            (self.status, 0),
        ):
            box.addWidget(w, stretch)
        self.setCentralWidget(shell)

    def _build_menus(self) -> None:
        a, bar = self.actions_, self.menuBar()

        def fill(menu: QMenu, *names: str | None) -> None:
            for name in names:
                if name:
                    menu.addAction(a[name])
                else:
                    menu.addSeparator()

        file = bar.addMenu(self.tr("&Datei"))
        fill(file, "open")
        self._recent_menu = file.addMenu(self.tr("Zuletzt verwendet"))
        fill(file, None, "save", "save_as", None, "close_tab", "quit")
        fill(
            bar.addMenu(self.tr("&Bearbeiten")),
            "undo", "redo", None, "copy", None, "find", "find_next", "find_prev",
        )  # fmt: skip
        view = bar.addMenu(self.tr("&Ansicht"))
        fill(view, "select", "hand", None, "zoom_in", "zoom_out", "zoom_100", "fit_page",
             "fit_width", None, "continuous", "sidebar", "organize", "fullscreen", None)  # fmt: skip
        modes = view.addMenu(self.tr("Design"))
        group = QActionGroup(self)
        self._mode_actions: dict[ThemeMode, QAction] = {}
        for mode, text in (
            (ThemeMode.SYSTEM, self.tr("Wie Windows")),
            (ThemeMode.LIGHT, self.tr("Hell")),
            (ThemeMode.DARK, self.tr("Dunkel")),
        ):
            action = QAction(text, self, checkable=True, checked=self._themes.mode is mode)
            action.triggered.connect(lambda _on, mode=mode: self._set_theme(mode))
            group.addAction(action)
            modes.addAction(action)
            self._mode_actions[mode] = action
        modes.addSeparator()
        fill(modes, "theme")
        self._pages_menu = bar.addMenu(self.tr("&Seiten"))
        fill(self._pages_menu, "organize", None, "rotate_left", "rotate_right", "duplicate",
             "delete_pages", None, "copy_pages", "paste_pages", None, "insert_blank",
             "insert_pdf", "insert_images")  # fmt: skip
        fill(
            bar.addMenu(self.tr("&Gehe zu")),
            "first", "prev", "next", "last", None, "next_tab", "prev_tab",
        )  # fmt: skip
        # Shortcuts must keep working while the menu bar is hidden in full screen.
        self.addActions([a[n] for n in a.names()])

    def _connect(self) -> None:
        a = self.actions_

        def on_canvas(name: str, fn) -> None:
            a[name].triggered.connect(lambda *_: self._with_canvas(fn))

        def on_view(name: str, fn) -> None:
            a[name].triggered.connect(lambda *_: self._with_view(fn))

        a["open"].triggered.connect(self.open_dialog)
        on_view("save", self.save)
        on_view("save_as", self.save_as)
        a["close_tab"].triggered.connect(lambda: self.close_tab(self.tabs.currentIndex()))
        a["quit"].triggered.connect(self.close)
        a["next_tab"].triggered.connect(lambda: self._cycle(1))
        a["prev_tab"].triggered.connect(lambda: self._cycle(-1))
        a["select"].triggered.connect(lambda: self._set_tool("select"))
        a["hand"].triggered.connect(lambda: self._set_tool("hand"))
        a["theme"].triggered.connect(self._toggle_theme)
        a["fullscreen"].toggled.connect(self._set_fullscreen)
        a["sidebar"].toggled.connect(self._set_sidebar)
        a["continuous"].toggled.connect(self._set_continuous)
        a["organize"].triggered.connect(lambda on: self._with_view(lambda v: v.set_organizing(on)))
        on_view("undo", lambda v: v.change("undo"))
        on_view("redo", lambda v: v.change("redo"))
        on_view("find", self._find)
        on_view("find_next", lambda v: v.search.step(1))
        on_view("find_prev", lambda v: v.search.step(-1))
        on_canvas("copy", lambda c: c.copy_selection())
        on_canvas("zoom_in", lambda c: c.step_zoom(1))
        on_canvas("zoom_out", lambda c: c.step_zoom(-1))
        on_canvas("zoom_100", lambda c: c.set_zoom(1.0))
        on_canvas("fit_page", lambda c: c.set_fit("page"))
        on_canvas("fit_width", lambda c: c.set_fit("width"))
        for name, target in (
            ("first", lambda n, _count: 0),
            ("prev", lambda n, _count: n - 1),
            ("next", lambda n, _count: n + 1),
            ("last", lambda _n, count: count - 1),
        ):
            a[name].triggered.connect(lambda *_, target=target: self._go(target))
        on_view("rotate_left", lambda v: self._rotate(v, -90))
        on_view("rotate_right", lambda v: self._rotate(v, 90))
        on_view("duplicate", lambda v: self._on_pages(v, "duplicate"))
        on_view("delete_pages", lambda v: self._on_pages(v, "delete"))
        on_view("copy_pages", self._copy_pages)
        on_view("paste_pages", self._paste_pages)
        on_view("insert_blank", self._insert_blank)
        on_view("insert_pdf", self._insert_pdf)
        on_view("insert_images", self._insert_images)
        self.status.page_entered.connect(lambda n: self._with_view(lambda v: self._show_page(v, n)))
        self.status.zoom_entered.connect(lambda z: self._with_canvas(lambda c: c.set_zoom(z)))
        self.empty.open_requested.connect(self.open_dialog)
        self.empty.file_chosen.connect(self.open_path)
        self.tabs.currentChanged.connect(self._tab_changed)
        self._worker.restarted.connect(self._worker_restarted)
        self._worker.gave_up.connect(self._worker_gave_up)
        self._themes.changed.connect(self._theme_changed)
        QGuiApplication.clipboard().dataChanged.connect(self._sync)

    def _with_view(self, fn: Callable[[DocumentView], None]) -> None:
        if view := self.current_view():
            fn(view)

    def _with_canvas(self, fn) -> None:
        self._with_view(lambda v: fn(v.canvas))

    # ------------------------------------------------------------ open
    def current_view(self) -> DocumentView | None:
        w = self.stack.currentWidget()
        return w if isinstance(w, DocumentView) else None

    def views(self) -> list[DocumentView]:
        return [self.tabs.tabData(i) for i in range(self.tabs.count())]

    def open_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, self.tr("PDF öffnen"), "", _PDF_FILTER)
        for p in paths:
            self.open_path(Path(p))

    def open_path(self, path: Path) -> None:
        path = path.resolve()
        for i, view in enumerate(self.views()):
            if view.path == path:
                self.tabs.setCurrentIndex(i)
                return
        if path not in self._opening:
            self._opening.add(path)
            self._load(self._new_view(path, self.store.new_folder()))

    def recover(self, orphans: list[Orphan]) -> None:
        """Offer unsaved work of a crashed run."""
        if not orphans:
            return
        answer = dialogs.ask_recovery(self, [o.source.name for o in orphans])
        for o in orphans:
            if answer == dialogs.RESTORE:
                self._load(self._new_view(o.source, o.folder))
            elif answer == dialogs.DROP:
                self.store.discard(o.folder)

    def _new_view(self, path: Path, folder: Path) -> DocumentView:
        view = DocumentView(self._worker, self.actions_, path, folder, self)
        view.hide()
        return view

    def _load(self, view: DocumentView, *, reload: bool = False) -> None:
        def opened(result, _payload) -> None:
            self._opening.discard(view.path)
            if reload and view not in self.views():
                return
            view.path = Path(result["path"])
            if not reload:
                self._add_tab(view)
                self._settings.add_recent(view.path)
                self._refresh_recent()
            view.apply(result)
            if result["repaired"]:
                text = self.tr("Die Datei war beschädigt und wird repariert angezeigt.")
                self.message.show_message("warning", f"{view.path.name}: {text}")

        def failed(code: str, message: str) -> None:
            if code in ("password_required", "password_wrong"):
                entered = dialogs.ask_password(self, view.path.name, message)
                if entered is not None:
                    view.password = entered
                    self._load(view, reload=reload)
                    return
            else:
                self.message.show_message("error", f"{view.path.name}: {message}")
                if code == "not_found":
                    self._settings.remove_recent(view.path)
                    self._refresh_recent()
            self._opening.discard(view.path)
            if reload and view in self.views():
                self._remove(view, keep_folder=True)
            elif not reload:
                view.deleteLater()

        self._worker.request(
            "open",
            {
                "session": view.session,
                "path": str(view.path),
                "folder": str(view.folder),
                "password": view.password,
            },
            opened,
            failed,
            priority=1,
            timeout_ms=60_000,
        )

    def _add_tab(self, view: DocumentView) -> None:
        self.stack.addWidget(view)
        c = view.canvas
        for signal in (c.zoom_changed, c.page_changed, c.selection_changed, view.changed):
            signal.connect(self._sync)
        c.render_failed.connect(lambda msg: self.message.show_message("error", msg))
        c.link_clicked.connect(lambda link: self._follow(view, link))
        view.failed.connect(lambda code, msg: self._change_failed(view, code, msg))
        for pages in (view.thumbs, view.grid):
            pages.files_dropped.connect(lambda files, at: self._insert_files(view, files, at))
            pages.copy_requested.connect(lambda: self._copy_pages(view))
            pages.paste_requested.connect(lambda: self._paste_pages(view))
            pages.delete_requested.connect(lambda: self._on_pages(view, "delete"))
            pages.customContextMenuRequested.connect(
                lambda pos, pages=pages: self._page_menu(view, pages, pos)
            )
        c.set_tool("hand" if self.actions_["hand"].isChecked() else "select")
        c.set_continuous(self.actions_["continuous"].isChecked())
        view.set_sidebar(self.actions_["sidebar"].isChecked())
        i = self.tabs.addTab(icon("file-text", "text_secondary"), "")
        self.tabs.setTabData(i, view)
        close = IconButton(icon_=icon("x"), label=self.tr("Tab schliessen"))
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(lambda: self.close_tab(self.views().index(view)))
        self.tabs.setTabButton(i, QTabBar.ButtonPosition.RightSide, close)
        self.tabs.setCurrentIndex(i)
        self._tab_changed(i)
        c.setFocus()

    # ------------------------------------------------------------ close
    def close_tab(self, index: int) -> None:
        if 0 <= index < self.tabs.count():
            view = self.tabs.tabData(index)
            self._settle(view, lambda: self._remove(view))

    def _settle(self, view: DocumentView, then: Callable[[], None]) -> None:
        """Continue with ``then`` once unsaved changes are saved or given up."""
        if view.busy:
            self.message.show_message("info", f"{view.path.name}: {view.busy}")
        elif not view.state["dirty"]:
            then()
        else:
            self.tabs.setCurrentIndex(self.views().index(view))
            match dialogs.ask_unsaved(self, view.path.name):
                case dialogs.SAVE:
                    self.save(view, then)
                case dialogs.DISCARD:
                    then()

    def _remove(self, view: DocumentView, *, keep_folder: bool = False) -> None:
        if view not in self.views():
            return
        view.release()
        self._worker.request(
            "close",
            {"session": view.session},
            lambda *_: None if keep_folder else self.store.discard(view.folder),
        )
        self.tabs.removeTab(self.views().index(view))
        self.stack.removeWidget(view)
        view.deleteLater()
        self._tab_changed(self.tabs.currentIndex())

    def closeEvent(self, event) -> None:
        if not self._quitting:
            for view in self.views():
                if view.busy or view.state["dirty"]:
                    event.ignore()
                    # Settle one document, then try again until none is left.
                    self._settle(view, lambda view=view: self._settled(view))
                    return
        self._quitting = True
        self._worker.shutdown()
        self.store.close()
        super().closeEvent(event)

    def _settled(self, view: DocumentView) -> None:
        self._remove(view)
        QTimer.singleShot(0, self.close)

    # ------------------------------------------------------------ save
    def save(self, view: DocumentView, then: Callable[[], None] | None = None) -> None:
        if view.state["dirty"] or then:
            view.save(view.path, overwrite=False, then=then)

    def save_as(self, view: DocumentView) -> None:
        name, _ = QFileDialog.getSaveFileName(
            self, self.tr("Speichern unter"), str(view.path), _PDF_FILTER
        )
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() != ".pdf":
            path = path.with_name(path.name + ".pdf")
        path = path.resolve()
        if any(v is not view and v.path == path for v in self.views()):
            self.message.show_message(
                "error", self.tr("{0} ist in einem anderen Tab geöffnet.").format(path.name)
            )
            return

        def saved() -> None:
            self._settings.add_recent(view.path)
            self._refresh_recent()

        view.save(path, overwrite=True, then=saved)

    def _change_failed(self, view: DocumentView, code: str, message: str) -> None:
        if code == "changed":
            if dialogs.confirm_overwrite(self, view.path.name):
                self.save_as(view)
            return
        if code == "locked":
            message += " " + self.tr("Mit «Speichern unter» können Sie eine Kopie sichern.")
        self.message.show_message("error", f"{view.path.name}: {message}")

    # ------------------------------------------------------------ pages
    def _go(self, target: Callable[[int, int], int]) -> None:
        def go(view: DocumentView) -> None:
            chosen = view.grid.selected_pages() if view.organizing else []
            here = chosen[0] if chosen else view.canvas.current_page
            self._show_page(view, target(here, view.canvas.page_count))

        self._with_view(go)

    @staticmethod
    def _show_page(view: DocumentView, page: int) -> None:
        if view.organizing:
            view.grid.select_pages([max(0, min(page, view.canvas.page_count - 1))])
        else:
            view.canvas.go_to_page(page)

    def _on_pages(self, view: DocumentView, kind: str, **args) -> None:
        if pages := view.target_pages():
            view.change(kind, pages=pages, **args)

    def _rotate(self, view: DocumentView, degrees: int) -> None:
        self._on_pages(view, "rotate", degrees=degrees)

    def _copy_pages(self, view: DocumentView) -> None:
        if pages := view.target_pages():
            QGuiApplication.clipboard().setMimeData(encode_pages(view.session, pages))

    def _clipboard_pages(self) -> tuple[str, list[int]] | None:
        mime = QGuiApplication.clipboard().mimeData()
        found = decode_pages(mime) if mime else None
        return found if found and found[0] in {v.session for v in self.views()} else None

    def _paste_pages(self, view: DocumentView) -> None:
        if found := self._clipboard_pages():
            source, pages = found
            view.change("session", source=source, pages=pages, at=view.insert_position())

    def _insert_blank(self, view: DocumentView) -> None:
        pages = view.target_pages() or [view.canvas.current_page]
        dialog = dialogs.BlankPageDialog(self, view.canvas.page_size(pages[-1]))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            w, h, count = dialog.values()
            view.change("blank", at=view.insert_position(), width=w, height=h, count=count)

    def _insert_pdf(self, view: DocumentView) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, self.tr("PDF zum Einfügen wählen"), str(view.path.parent), _PDF_FILTER
        )
        if name:
            self._insert_pdf_file(view, Path(name), view.insert_position())

    def _insert_pdf_file(self, view: DocumentView, path: Path, at: int, password=None) -> None:
        def found(info, _payload) -> None:
            dialog = dialogs.PageRangeDialog(self, path.name, info["count"])
            if dialog.exec() == QDialog.DialogCode.Accepted:
                view.change("file", at=at, path=str(path), pages=dialog.pages, password=password)

        def failed(code: str, message: str) -> None:
            if code in ("password_required", "password_wrong"):
                entered = dialogs.ask_password(self, path.name, message)
                if entered is not None:
                    self._insert_pdf_file(view, path, at, entered)
            else:
                self.message.show_message("error", f"{path.name}: {message}")

        self._worker.request("inspect", {"path": str(path), "password": password}, found, failed)

    def _insert_images(self, view: DocumentView) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, self.tr("Bilder wählen"), str(view.path.parent),
            self.tr("Bilder (*.png *.jpg *.jpeg)"),
        )  # fmt: skip
        if names:
            self._insert_image_files(view, [Path(n) for n in names], view.insert_position())

    def _insert_image_files(self, view: DocumentView, paths: list[Path], at: int) -> None:
        dialog = dialogs.ImagePagesDialog(self, len(paths))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            view.change("images", at=at, paths=[str(p) for p in paths], size=dialog.size())

    def _insert_files(self, view: DocumentView, files: list[Path], at: int) -> None:
        """Files dropped between pages. Images go together; PDFs one at a time."""
        images = [f for f in files if f.suffix.lower() in IMAGE_SUFFIXES]
        pdfs = [f for f in files if f not in images]
        if (images and pdfs) or len(pdfs) > 1:
            self.message.show_message(
                "info", self.tr("Bitte entweder Bilder oder ein einzelnes PDF ablegen.")
            )
        elif images:
            QTimer.singleShot(0, lambda: self._insert_image_files(view, images, at))
        elif pdfs:
            self._insert_pdf_file(view, pdfs[0], at)

    def _page_menu(self, view: DocumentView, pages: PageList, pos) -> None:
        index = pages.indexAt(pos)
        if index.isValid() and index.row() not in pages.selected_pages():
            pages.select_pages([index.row()])
        menu = QMenu(self)
        for action in self._pages_menu.actions()[2:]:
            menu.addAction(action)
        menu.exec(pages.viewport().mapToGlobal(pos))
        menu.deleteLater()

    # ------------------------------------------------------------ navigation
    def _find(self, view: DocumentView) -> None:
        view.set_organizing(False)
        view.search.open_search()

    def _follow(self, view: DocumentView, link: dict) -> None:
        if "page" in link:
            view.canvas.go_to_page(link["page"], link["y"])
            return
        url = QUrl(link.get("uri", ""))
        if url.scheme().lower() not in ("http", "https", "mailto"):
            self.message.show_message(
                "info", self.tr("Dieser Link wird aus Sicherheitsgründen nicht geöffnet.")
            )
        elif dialogs.confirm_link(self, url.toString()):
            QDesktopServices.openUrl(url)

    def _cycle(self, step: int) -> None:
        if n := self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % n)

    def _tab_changed(self, index: int) -> None:
        view = self.tabs.tabData(index) if index >= 0 else None
        self.stack.setCurrentWidget(view or self.empty)
        self._sync()

    # ------------------------------------------------------------ worker
    def _worker_restarted(self) -> None:
        for view in self.views():
            view.busy = ""
            view.canvas.reset_render()
            view.thumbs.reset_render()
            view.grid.reset_render()
            self._load(view, reload=True)
        self._opening.clear()
        self.message.show_message(
            "warning", self.tr("Die PDF-Verarbeitung wurde nach einem Fehler neu gestartet.")
        )

    def _worker_gave_up(self) -> None:
        for view in self.views():
            view.busy = ""
        self.message.show_message(
            "error",
            self.tr("Die PDF-Verarbeitung startet nicht mehr. Bitte PDF Studio neu öffnen."),
        )

    # ------------------------------------------------------------ state
    def _set_tool(self, tool: str) -> None:
        for view in self.views():
            view.canvas.set_tool(tool)

    def _set_sidebar(self, on: bool) -> None:
        self._settings["sidebar"] = on
        for view in self.views():
            view.set_sidebar(on)

    def _set_continuous(self, on: bool) -> None:
        self._settings["continuous"] = on
        for view in self.views():
            view.canvas.set_continuous(on)

    def _set_fullscreen(self, on: bool) -> None:
        for w in (self.menuBar(), self.command_bar):
            w.setVisible(not on)
        if on:
            self.showFullScreen()
        else:
            self.showNormal()
        for view in self.views():
            view.set_sidebar(not on and self.actions_["sidebar"].isChecked())
        self._sync()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.actions_["fullscreen"].setChecked(False)
        else:
            super().keyPressEvent(event)

    def _toggle_theme(self) -> None:
        dark = theme.tokens() is theme.DARK
        self._set_theme(ThemeMode.LIGHT if dark else ThemeMode.DARK)

    def _set_theme(self, mode: ThemeMode) -> None:
        self._themes.set_mode(mode)
        self._mode_actions[mode].setChecked(True)
        self._settings["theme"] = mode.value

    def _theme_changed(self) -> None:
        self.empty.refresh_icons()
        self.message.refresh_icons()
        self.update()

    def _refresh_recent(self) -> None:
        recent = self._settings.recent
        self.empty.set_recent(recent)
        self._recent_menu.clear()
        self._recent_menu.setEnabled(bool(recent))
        for path in recent:
            action = self._recent_menu.addAction(path.name.replace("&", "&&"))
            action.setToolTip(str(path))
            action.triggered.connect(lambda _on=False, path=path: self.open_path(path))
        self._recent_menu.setToolTipsVisible(True)
        self._recent_menu.addSeparator()
        clear = self._recent_menu.addAction(self.tr("Liste leeren"))
        clear.triggered.connect(self._clear_recent)

    def _clear_recent(self) -> None:
        self._settings["recent"] = []
        self._refresh_recent()

    def _sync(self, *_args) -> None:
        """Bring title, tabs, status bar and action states in line with the documents."""
        if self._quitting:
            return
        for i, v in enumerate(self.views()):
            if v is None:  # a tab that is just being added
                continue
            mark = "• " if v.state["dirty"] else ""
            # "&" would otherwise be swallowed as a mnemonic.
            self.tabs.setTabText(i, mark + v.path.name.replace("&", "&&"))
            self.tabs.setTabToolTip(i, str(v.path))
        view = self.current_view()
        a = self.actions_
        full = self.isFullScreen()
        a.set_document_open(view is not None)
        self._tab_row.setVisible(view is not None and not full)
        self.status.setVisible(view is not None and not full)
        if view is None or not view.canvas.page_count:
            self.setWindowTitle(APP_NAME)
            self.status.clear()
            return
        c, state = view.canvas, view.state
        organizing = view.organizing
        pages = view.target_pages()
        count = c.page_count
        mark = "• " if state["dirty"] else ""
        self.setWindowTitle(f"{mark}{view.path.name} – {APP_NAME}")
        self.status.setEnabled(True)
        here = min(pages[0] if organizing and pages else c.current_page, count - 1)
        self.status.set_page(here, count)
        self.status.set_zoom(c.zoom)
        self.status.set_zoom_enabled(not organizing)
        saved = self.tr("Nicht gespeichert") if state["dirty"] else self.tr("Gespeichert")
        self.status.set_state(view.busy or saved)
        if len(pages) > 1:
            self.status.set_info(self.tr("{0} von {1} Seiten gewählt").format(len(pages), count))
        else:
            self.status.set_size(*c.page_size(here))
        ready = not view.busy
        a["organize"].setChecked(organizing)
        a["save"].setEnabled(ready and state["dirty"])
        a["save_as"].setEnabled(ready)
        for name, label in (("undo", state["undo"]), ("redo", state["redo"])):
            a[name].setEnabled(ready and bool(label))
            a.set_hint(name, label)
        editable = ready and not state["blocked"]
        for name in _PAGE_ACTIONS:
            a[name].setEnabled(editable)
        for name in ("rotate_left", "rotate_right", "duplicate"):
            a[name].setEnabled(editable and bool(pages))
        a["delete_pages"].setEnabled(editable and 0 < len(pages) < count)
        a["copy_pages"].setEnabled(bool(pages))
        a["paste_pages"].setEnabled(editable and self._clipboard_pages() is not None)
        a["copy"].setEnabled(c.has_selection() and not organizing)
        for name in ("zoom_in", "zoom_out", "zoom_100", "fit_page", "fit_width", "select", "hand",
                     "sidebar"):  # fmt: skip
            a[name].setEnabled(not organizing)
        for name in ("first", "prev"):
            a[name].setEnabled(here > 0)
        for name in ("next", "last"):
            a[name].setEnabled(here < count - 1)

    # ------------------------------------------------------------ events
    @staticmethod
    def _dropped(event) -> list[Path]:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        return [p for p in paths if p.suffix.lower() == ".pdf"]

    def dragEnterEvent(self, event) -> None:
        if self._dropped(event):
            event.acceptProposedAction()
            self.empty.set_drop_active(True)

    def dragLeaveEvent(self, _event) -> None:
        self.empty.set_drop_active(False)

    def dropEvent(self, event) -> None:
        self.empty.set_drop_active(False)
        for path in self._dropped(event):
            self.open_path(path)
