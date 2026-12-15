"""Application shell: menus, command bar, document tabs, status bar (reference: mockup 02)."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QEvent, QMimeData, QProcess, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCursor,
    QDesktopServices,
    QGuiApplication,
    QImage,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMenu,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure import setup
from pdfunleashed.infrastructure.ocr import server as ocr_server
from pdfunleashed.infrastructure.storage.sessions import Orphan, SessionStore
from pdfunleashed.infrastructure.storage.settings import Settings
from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import dialogs, i18n, page_dialogs, theme
from .actions import ActionRegistry
from .assistant import Assistant
from .batch import Batch
from .batch_dialog import BatchDialog
from .clean_dialog import CleanDialog
from .codes_dialog import CodesDialog, CodeSearch
from .compare_dialog import ChooseDialog, CompareDialog
from .components import IconButton, MessageBar
from .document_view import DocumentView
from .e_invoice_dialog import EInvoiceDialog
from .edit_layer import SHAPES, STAMPS
from .help_dialog import HelpDialog
from .home import HomePage, Recent
from .icons import icon
from .jobs import JobRun
from .local_ai import LocalAi, MeaningSearch
from .measure import COLOUR as MEASURE_COLOUR
from .pages import IMAGE_SUFFIXES, PageList, decode_pages, encode_pages
from .pages import MIME as PAGE_MIME
from .protect import Protection
from .qr_bill_dialog import QrBillDialog
from .rebuild_dialog import RebuildDialog
from .rename_dialog import RenameDialog
from .replace_dialog import ReplaceDialog
from .ribbon import Ribbon
from .setup_dialogs import Installer, confirm_install
from .shrink_dialog import ShrinkDialog
from .side_panel import ASSISTANT, ATTACHMENTS
from .signatures_dialog import SignaturesDialog, summary
from .speech_bar import SpeechBar
from .status_bar import StatusBar
from .table_dialog import TableDialog
from .theme import ThemeManager, ThemeMode
from .turn_dialog import TurnDialog
from .updates import AboutDialog, Updates
from .updates import allowed as updates_allowed

APP_NAME = "PDF Unleashed"
OBJECT_MIME = "application/x-pdfunleashed-objects"
EDIT_TOOLS = ("edit", "add_text", "add_image", "sign", "tick", *SHAPES, "ink", "form_fields")
_READ_TOOLS = ("select", "hand", "area")
TAB_TOOLS = {
    "start": _READ_TOOLS, "view": _READ_TOOLS, "pages": _READ_TOOLS, "extras": (*_READ_TOOLS, "measure"),
    "ocr": (*_READ_TOOLS, "ocr_area"), "protect": (*_READ_TOOLS, "redact", "seal"), "edit": (*EDIT_TOOLS, "hand"), "comment": (*_READ_TOOLS, "note", "stamp", "ink"),
}  # fmt: skip
_PDF_FILTER = "PDF-Dateien (*.pdf)"
# Beside the settings: pictures of the signature and the initials.
INK_FILES = {"signature": "signature.png", "initials": "initials.png"}
_PAGE_ACTIONS = (
    "pages_earlier", "pages_later",
    "rotate_left", "rotate_right", "turn", "duplicate", "delete_pages", "paste_pages",
    "insert_blank", "insert_pdf", "insert_images", "insert_pages", "crop", "page_size",
    "interleave", "page_text", "page_numbers", "header_footer", "watermark", "bates", "ocr_remove",
    "qr_create",
)  # fmt: skip


class MainWindow(QMainWindow):
    def __init__(
        self, worker: WorkerClient, themes: ThemeManager, store: SessionStore, settings: Settings
    ):
        super().__init__()
        self._worker, self._themes = worker, themes
        self.store, self._settings = store, settings
        self._quitting = False
        self._ocr: WorkerClient | None = None
        self._opening: set[Path] = set()
        self._file_search = None  # the dialog, kept with its results while the window lives
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon("app"))
        self.resize(1280, 860)
        self.setMinimumSize(640, 480)
        self.setAcceptDrops(True)
        self.actions_ = ActionRegistry(self)
        self.actions_.apply_own(self._settings["keys"])
        self._build()
        self._waiting_for: tuple[set[Path], Callable[[], None]] | None = None
        self.protection = Protection(self)
        self.ai = LocalAi(self)
        self._build_menus()
        self._connect()
        a = self.actions_
        a["select"].setChecked(True)
        a["sidebar"].setChecked(settings["sidebar"])
        a["continuous"].setChecked(settings["continuous"])
        self._left: list[str] = []
        self._refresh_session()
        self._refresh_recent()
        self._sync()
        self.empty.setFocus()

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        a = self.actions_
        self._file_menu = QMenu(self)
        self.ribbon = Ribbon(a, self._file_menu)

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
        self.tabs.tabBarDoubleClicked.connect(self._rename_tab)
        self.tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(self._tab_menu)
        row.addWidget(self.tabs)
        add = IconButton(icon_=icon("plus"), label=self.tr("Weiteres PDF öffnen"))
        add.clicked.connect(self.open_dialog)
        row.addWidget(add)
        row.addStretch()

        self.message = MessageBar()
        self.speech = SpeechBar(self._settings)
        self.speech.stopped.connect(self._sync)
        self.speech.problem.connect(lambda text: self.message.show_message("info", text))
        self.updates = Updates(self, self._settings)
        self.updates.said.connect(self.message.show_message)
        self.updates.wants_restart.connect(self.close)
        self.ribbon.add_notice(self.updates.button)
        self.empty = HomePage([
            ("merge", self.tr("Zusammenführen"), "combine"),
            ("images_to_pdf", self.tr("Bilder zu PDF"), "images"),
            ("with:ocr_all", self.tr("Text erkennen"), "scan-search"),
            ("with:fill", self.tr("Formular ausfüllen"), "text-cursor-input"),
            ("with:sign", self.tr("Unterschreiben"), "signature"),
            ("with:shrink", self.tr("Datei verkleinern"), "shrink"),
            ("with:codes", self.tr("QR-Rechnung"), "qr-code"),
            ("batch", self.tr("Mehrere Dateien"), "layers"),
            ("search_files", self.tr("In Ordner suchen"), "folder-search"),
        ])  # fmt: skip
        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        # Side by side: a second document on the right, the one on the left changes with the tabs.
        self.beside = QStackedWidget()
        self.beside.hide()
        self.panes = QSplitter(Qt.Orientation.Horizontal)
        self.panes.setChildrenCollapsible(False)
        self.panes.addWidget(self.stack)
        self.panes.addWidget(self.beside)
        self._pair: DocumentView | None = None
        self._following = False  # «Gemeinsam blättern» is moving the other document
        self._sidebar_for_pair = False  # the sidebar changes for side by side, not by choice
        self.status = StatusBar(a)

        shell = QWidget(objectName="shell")
        box = QVBoxLayout(shell)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        for w, stretch in (
            (self.ribbon, 0),
            (self._tab_row, 0),
            (self.message, 0),
            (self.speech, 0),
            (self.panes, 1),
            (self.status, 0),
        ):
            box.addWidget(w, stretch)
        self.setCentralWidget(shell)

    def _build_menus(self) -> None:
        a = self.actions_

        def fill(menu: QMenu, *names: str | None) -> None:
            for name in names:
                if name:
                    menu.addAction(a[name])
                else:
                    menu.addSeparator()

        file = self._file_menu
        fill(file, "new", "open")
        self._recent_menu = file.addMenu(self.tr("Zuletzt verwendet"))
        # Ways to save, the file itself, printing, what is inside, several files at once.
        fill(file, None, "save", "save_as", "pdfa", "shrink", "export", None, "rename", "reveal",
             None, "print", None, "properties", "attachments", "compare", None, "merge", "split",
             "images_to_pdf", "batch", "search_files", None)  # fmt: skip
        modes = file.addMenu(icon("palette"), self.tr("Design"))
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
        speaking = file.addMenu(icon("languages"), self.tr("Sprache (Language)"))
        spoken = QActionGroup(self)
        now = self._settings["language"]
        for code, name in {"": self.tr("Wie Windows"), **i18n.LANGUAGES}.items():
            action = QAction(name, self, checkable=True, checked=now == code)
            action.triggered.connect(lambda _on, code=code: self._set_language(code))
            spoken.addAction(action)
            speaking.addAction(action)
        if setup.portable_root() and not setup.runs_installed():
            file.addAction(self.tr("Auf diesem Computer einrichten …")).triggered.connect(
                self._setup
            )
        if setup.runs_installed():
            self._default_action = file.addAction(self.tr("Als Standard für PDF wählen …"))
            self._default_action.triggered.connect(self._choose_default)
            file.aboutToShow.connect(
                lambda: self._default_action.setVisible(not setup.is_default())
            )
        fill(file, None, *(["ai_models"] if self.ai.allowed else []), "shortcuts")
        if setup.portable_root() and updates_allowed():
            file.addAction(self.updates.search)
            file.addAction(self.updates.automatic)
        file.addAction(self.tr("Über PDF Unleashed")).triggered.connect(
            lambda: AboutDialog(self, self.updates).exec()
        )
        fill(file, None, "close_tab", "quit")

        self._pages_menu = QMenu(self)
        fill(self._pages_menu, "organize", None,
             "pages_earlier", "pages_later", None, "rotate_left", "rotate_right", "turn", "duplicate",
             "delete_pages", None, "copy_pages", "paste_pages", None, "insert_blank",
             "insert_pdf", "insert_images", "interleave")  # fmt: skip

        inserting = QMenu(self)
        fill(inserting, "insert_blank", "insert_pdf", "insert_images", None, "paste_pages", None,
             "interleave")  # fmt: skip
        self.ribbon.add_menu("insert_pages", inserting, only=True)
        lettering = QMenu(self)
        fill(lettering, "page_numbers", "header_footer", "watermark", None, "bates")
        self.ribbon.add_menu("page_text", lettering, only=True)

        stamps = QMenu(self)
        for name in STAMPS:
            stamps.addAction(name).triggered.connect(lambda _=False, n=name: self._use_stamp(n))
        stamps.addSeparator()
        stamps.addAction(self.tr("Eigener Text …")).triggered.connect(self._own_stamp)
        self.ribbon.add_menu("stamp", stamps)
        ticks = QMenu(self)
        for kind, text, name in (
            ("check", self.tr("Häkchen"), "check"), ("cross", self.tr("Kreuz"), "x"),
            ("date", self.tr("Heutiges Datum"), "clock"),
        ):  # fmt: skip
            ticks.addAction(icon(name), text).triggered.connect(
                lambda _=False, k=kind: self._use_tick(k)
            )
        self.ribbon.add_menu("tick", ticks)
        finding = QMenu(self)
        fill(finding, "find", "replace", None, "search_files")
        self.ribbon.add_menu("find", finding)
        bills = QMenu(self)
        fill(bills, "codes", "qr_create", None, "e_invoice")
        self.ribbon.add_menu("bills", bills, only=True)
        signing = QMenu(self)
        fill(signing, "sign_digital", "signatures")
        self.ribbon.add_menu("signing", signing, only=True)
        measuring = QMenu(self)
        kinds = QActionGroup(measuring)
        self._measure_kinds = {}
        for kind, text, name in (
            ("length", self.tr("Strecke messen"), "ruler"),
            ("path", self.tr("Streckenzug messen"), "spline"),
            ("area", self.tr("Fläche messen"), "square"),
            ("angle", self.tr("Winkel messen"), "triangle-right"),
        ):  # fmt: skip
            act = measuring.addAction(icon(name), text)
            act.setCheckable(True)
            act.setChecked(kind == "length")
            kinds.addAction(act)
            act.triggered.connect(lambda _=False, k=kind: self._use_measure(k))
            self._measure_kinds[kind] = act
        measuring.addSeparator()
        measuring.addAction(self.tr("Massstab festlegen …")).triggered.connect(self._set_scale)
        measuring.addSeparator()
        measuring.addAction(self.tr("Alle Messungen ins PDF übernehmen")).triggered.connect(
            lambda: self._with_view(lambda v: v.canvas.measure.keep())
        )
        measuring.addAction(self.tr("Alle Messungen löschen")).triggered.connect(
            lambda: self._with_view(lambda v: v.canvas.measure.clear())
        )
        self.ribbon.add_menu("measure", measuring)
        pairing = QMenu(self)
        self._sync_scroll = pairing.addAction(self.tr("Gemeinsam blättern"))
        self._sync_scroll.setCheckable(True)
        self._sync_scroll.setChecked(self._settings["sync_scroll"])
        self._sync_scroll.toggled.connect(self._sync_scroll_toggled)
        self.ribbon.add_menu("side_by_side", pairing)
        designing = QMenu(self)
        field_kinds = QActionGroup(designing)
        self._field_kinds = {}
        for kind, text, name in (
            ("text", self.tr("Textfeld"), "text-cursor-input"),
            ("lines", self.tr("Mehrzeiliges Textfeld"), "align-left"),
            ("check", self.tr("Kontrollkästchen"), "square-check"),
            ("choice", self.tr("Auswahlliste"), "list"),
        ):  # fmt: skip
            act = designing.addAction(icon(name), text)
            act.setCheckable(True)
            act.setChecked(kind == "text")
            field_kinds.addAction(act)
            act.triggered.connect(lambda _=False, k=kind: self._use_field_kind(k))
            self._field_kinds[kind] = act
        designing.addSeparator()
        fill(designing, "make_form")
        self.ribbon.add_menu("form_fields", designing)
        filling = QMenu(self)
        fill(filling, "flatten")
        self.ribbon.add_menu("fill", filling)
        signing = QMenu(self)
        signing.addAction(self.tr("Neue Unterschrift …")).triggered.connect(
            lambda: self._new_signature()
        )
        signing.addSeparator()
        signing.addAction(self.tr("Kürzel auf allen Seiten …")).triggered.connect(
            lambda: self._with_view(self._initials_everywhere)
        )
        signing.addAction(self.tr("Neues Kürzel …")).triggered.connect(
            lambda: self._new_signature("initials")
        )
        self.ribbon.add_menu("sign", signing)
        self._choice("spread", (
            ("", self.tr("Eine Seite")), ("pair", self.tr("Zwei Seiten")),
            ("book", self.tr("Zwei Seiten, Titelseite allein")),
        ), lambda c, v: c.set_spread(v))  # fmt: skip
        self._choice("colours", (
            ("normal", self.tr("Weiss")), ("sepia", self.tr("Sepia")), ("night", self.tr("Nacht")),
        ), lambda c, v: c.set_colours(v))  # fmt: skip
        self.addActions([a[n] for n in a.names()])  # so that all shortcuts work

    def _choice(self, name: str, choices, use: Callable) -> None:
        """A button on the ribbon with a few ways to see pages, kept in the settings."""
        menu, group = QMenu(self), QActionGroup(self)

        def choose(value: str) -> None:
            self._settings[name] = value
            for view in self.views():
                use(view.canvas, value)

        for value, text in choices:
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(self._settings[name] == value)
            action.triggered.connect(lambda _on=False, value=value: choose(value))
            group.addAction(action)
        self.ribbon.add_menu(name, menu, only=True)
        self.actions_[name].triggered.connect(lambda: menu.popup(QCursor.pos()))

    def _connect(self) -> None:
        a = self.actions_

        def on_canvas(name: str, fn) -> None:
            a[name].triggered.connect(lambda *_: self._with_canvas(fn))

        def on_view(name: str, fn) -> None:
            a[name].triggered.connect(lambda *_: self._with_view(fn))

        def on_document(name: str, fn) -> None:
            """For what needs the document as it is, with what is just being typed."""
            on_view(name, lambda view: view.settle(lambda: fn(view)))

        a["open"].triggered.connect(self.open_dialog)
        on_document("save", self.save)
        on_document("save_as", self.save_as)
        a["close_tab"].triggered.connect(lambda: self.close_tab(self.tabs.currentIndex()))
        a["quit"].triggered.connect(self.close)
        a["next_tab"].triggered.connect(lambda: self._cycle(1))
        a["prev_tab"].triggered.connect(lambda: self._cycle(-1))
        for name in ("select", "hand", "add_text", "add_image", *SHAPES, "ink", "note", "stamp",
                     "area", "ocr_area", "tick", "measure", "form_fields"):  # fmt: skip
            a[name].triggered.connect(lambda _=False, name=name: self._pick_tool(name))
        a["edit_tool"].triggered.connect(lambda: self._pick_tool("edit"))
        a["sign"].triggered.connect(self._sign)
        for name in ("highlight", "underline", "strikeout"):
            on_view(name, lambda v, name=name: self._mark(v, name))
        on_view("delete_object", lambda v: v.layer.delete())
        on_view("to_front", lambda v: v.layer.order(True))
        on_view("to_back", lambda v: v.layer.order(False))
        a["object_panel"].triggered.connect(
            lambda on: self._with_view(lambda v: v.panel.setVisible(on))
        )
        on_view("image_replace", self._replace_image)
        a["crop_image"].triggered.connect(
            lambda on: self._with_view(lambda v: v.layer.set_cropping(on))
        )
        on_view("paste", self._paste)
        on_document("print", self._print)
        on_view("crop", self._crop)
        on_view("turn", self._turn)
        on_view("page_size", self._page_size)
        on_view("page_numbers", lambda v: self._repeat(v, "number"))
        on_view("bates", lambda v: self._repeat(v, "bates"))
        on_view("header_footer", lambda v: self._repeat(v, "header"))
        on_view("watermark", lambda v: self._repeat(v, "watermark"))
        on_document("export", self._export)
        on_document("split", self._split)
        on_view("ocr_all", lambda v: self._recognise(v, v.model.pages))
        on_view("ocr_page", lambda v: self._recognise(v, [v.model.pages[v.page]]))
        on_view("ocr_remove", self._remove_ocr)
        on_document("shrink", self._shrink)
        on_document("pdfa", self.protection.archive)
        on_document("rebuild", self._rebuild)
        on_document("compare", self._compare)
        on_view("read_aloud", self._read_aloud)
        on_view("rename", self._rename)
        on_view("reveal", self._reveal)
        on_view("copy_path", lambda v: QGuiApplication.clipboard().setText(str(v.path)))
        on_view("close_others", self._close_others)
        a["side_by_side"].toggled.connect(
            lambda on: self._side_by_side(on) if on != (self._pair is not None) else None
        )
        QApplication.instance().focusChanged.connect(self._focus_moved)
        on_document("codes", self._codes)
        on_view("qr_create", self._qr_create)
        on_document("e_invoice", self._e_invoice)
        on_document("table", self._table)
        on_view("fill", self._fill)
        on_document("flatten", self._flatten)
        on_document("make_form", self._make_form)
        on_view("redact", self.protection.mark)
        on_view("redact_find", self.protection.find)
        on_document("redact_apply", self.protection.apply)
        on_document("protect", self.protection.set_password)
        on_document("share_check", self.protection.share_check)
        on_document("accessibility", self.protection.accessibility)
        on_document("unprotect", self.protection.remove_password)
        on_view("properties", self.protection.properties)
        on_view("signatures", self._show_signatures)
        on_view("sign_digital", self.protection.sign_digital)
        a["merge"].triggered.connect(lambda: self.merge())
        a["ai_models"].triggered.connect(self.ai.overview)
        a["batch"].triggered.connect(lambda: self.batch())
        a["shortcuts"].triggered.connect(self._help)
        a["search_command"].triggered.connect(self.ribbon.focus_search)
        self.ribbon.tab_changed.connect(self._ribbon_changed)
        a["theme"].triggered.connect(self._toggle_theme)
        a["fullscreen"].toggled.connect(self._set_fullscreen)
        a["sidebar"].toggled.connect(self._set_sidebar)
        a["continuous"].toggled.connect(self._set_continuous)
        a["organize"].triggered.connect(lambda on: self._organize(on))
        on_view("undo", lambda v: v.change("undo"))
        on_view("redo", lambda v: v.change("redo"))
        on_view("find", self._find)
        a["search_files"].triggered.connect(self._search_files)
        on_view("replace", self._replace)
        on_view("find_next", lambda v: v.search.step(1))
        on_view("find_prev", lambda v: v.search.step(-1))
        on_view("copy", self._copy)
        on_canvas("zoom_in", lambda c: c.step_zoom(1))
        on_canvas("zoom_out", lambda c: c.step_zoom(-1))
        on_canvas("zoom_100", lambda c: c.set_zoom(1.0))
        on_canvas("fit_page", lambda c: c.set_fit("page"))
        on_canvas("fit_width", lambda c: c.set_fit("width"))
        for name, target in (
            ("first", lambda n, _count: 0),
            ("prev", None),
            ("next", None),
            ("last", lambda _n, count: count - 1),
        ):
            if target:
                a[name].triggered.connect(lambda *_, target=target: self._go(target, far=True))
        a["prev"].triggered.connect(lambda: self._step(-1))
        a["next"].triggered.connect(lambda: self._step(1))
        on_view("pages_earlier", lambda v: v.shift_pages(-1))
        on_view("pages_later", lambda v: v.shift_pages(1))
        on_view("rotate_left", lambda v: self._rotate(v, -90))
        on_view("rotate_right", lambda v: self._rotate(v, 90))
        on_view("duplicate", lambda v: self._on_pages(v, "duplicate"))
        on_view("delete_pages", lambda v: self._on_pages(v, "delete"))
        on_document("clean_scan", self._clean_scan)
        on_view("bookmark", lambda v: v.add_bookmark())
        on_view("comments", self._show_comments)
        on_view("attachments", self._show_attachments)
        on_view("back", lambda v: v.travel(-1))
        on_view("forward", lambda v: v.travel(1))
        a["present"].toggled.connect(self._present)
        on_view("copy_pages", self._copy_pages)
        on_view("paste_pages", self._paste_pages)
        on_view("insert_blank", self._insert_blank)
        on_view("interleave", self._interleave)
        on_view("insert_pdf", self._insert_pdf)
        on_view("insert_images", self._insert_images)
        self.status.page_entered.connect(
            lambda n: self._with_view(lambda v: self._show_page(v, n, far=True))
        )
        self.status.zoom_entered.connect(lambda z: self._with_canvas(lambda c: c.set_zoom(z)))
        a["new"].triggered.connect(self.new_document)
        a["images_to_pdf"].triggered.connect(lambda: self.images_to_pdf())
        self.empty.command.connect(self._start)
        self.empty.forget.connect(self._forget)
        self.empty.pin.connect(self._pin)
        self.empty.resume.connect(self._resume)
        self.empty.file_chosen.connect(self.open_path)
        self._hint: tuple[DocumentView | None, str] = (None, "")
        self.tabs.currentChanged.connect(self._tab_changed)
        self._worker.restarted.connect(self._worker_restarted)
        self._worker.gave_up.connect(self._worker_gave_up)
        self._themes.changed.connect(self._theme_changed)
        QGuiApplication.clipboard().dataChanged.connect(self._sync)

    def _with_view(self, fn: Callable[[DocumentView], None]) -> None:
        if view := self.current_view():
            fn(view)

    def _with_canvas(self, fn) -> None:
        self._with_view(lambda v: fn(v.review.canvas if v.reviewing else v.canvas))

    # ------------------------------------------------------------ open
    def receive(self, files: list[Path]) -> None:
        """The program was started once more: show this window, with the files as new tabs."""
        if self._quitting:
            return
        if QApplication.activeModalWidget():  # a question is being answered: after that
            QApplication.alert(self)
            QTimer.singleShot(400, lambda: self.receive(files))
            return
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        for path in files:
            self.open_path(path)

    def current_view(self) -> DocumentView | None:
        i = self.tabs.currentIndex()
        return self.tabs.tabData(i) if i >= 0 else None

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
        view = DocumentView(self._worker, self.actions_, path, folder, self._recogniser, self)
        view.canvas.verticalScrollBar().valueChanged.connect(lambda _=0: self._scroll_along(view))
        if self.ai.allowed:
            meanings = MeaningSearch(self.ai, self._worker, view.session)
            view.search.use_ai(meanings, lambda: self.ai.offer("meaning"),
                               lambda: view.model.pages)  # fmt: skip
            view.assistant = Assistant(view.side.assistant, self.ai, self._worker, view.session,
                                       view.canvas, meanings, lambda: view.model.pages)  # fmt: skip
            view.side.shown.connect(lambda n: n == ASSISTANT and view.assistant.refresh())
        else:
            view.side.assistant_tab.hide()
        view.panel.closed.connect(lambda: (view.panel.hide(), self._sync()))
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
            if not reload:
                QTimer.singleShot(0, lambda: self._restore_place(view))
                self._offer_ocr(view)
                QTimer.singleShot(0, self._opened)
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
        view.review.canvas.zoom_changed.connect(self._sync)
        view.review.accepted.connect(lambda: self._accept_ocr(view))
        view.review.discarded.connect(lambda: self._end_review(view))
        view.review.upright_wanted.connect(lambda page, turn: self._upright(view, page, turn))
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
        files = view.side.attachments
        files.add_wanted.connect(lambda: self._attach(view))
        files.save_wanted.connect(lambda e: self._save_attachment(view, e))
        files.delete_wanted.connect(lambda e: view.change("detach", key=e["key"]))
        view.search.replace_all.connect(lambda *a: self._replace_all(view, *a))
        view.layer.tool_finished.connect(self._base_tool)
        view.layer.selection_changed.connect(self._sync)
        view.layer.refused.connect(view.notice)
        view.layer.read_wanted.connect(lambda n, box: self._recognise_area(view, n, box))
        view.layer.area_changed.connect(self._sync)
        view.layer.nothing_to_fill.connect(lambda: self._nothing_to_fill(view))
        view.layer.image_wanted.connect(lambda place: self._choose_image(view, place))
        view.layer.seal_placed.connect(lambda n, box: self.protection.sealed(view, n, box))
        view.layer.signature = self._signature()
        view.canvas.measure.changed.connect(
            lambda text: self.status.set_info(text) if view is self.current_view() else None
        )
        view.canvas.measure.keep_wanted.connect(lambda items: self._keep_measurements(view, items))
        view.canvas.design.told.connect(lambda text: self.message.show_message("info", text))
        bubble = view.area_bubble
        bubble.text_wanted.connect(lambda: self._copy_area_text(view))
        bubble.image_wanted.connect(
            lambda: self._area_image(view, QGuiApplication.clipboard().setImage)
        )
        bubble.save_wanted.connect(lambda: self._save_area(view))
        bubble.table_wanted.connect(lambda: self._table(view))
        bubble.cut_wanted.connect(lambda: self._cut_area(view))
        view.notice.connect(lambda msg: self.message.show_message("info", msg))
        view.still_marked.connect(self.protection.remind)
        view.grid.doubleClicked.connect(lambda _i: self.ribbon.set_tab("start"))
        view.style_bar.set_tab(self.ribbon.tab)
        c.set_tool(self._tool)
        c.set_continuous(self.actions_["continuous"].isChecked())
        c.set_spread(self._settings["spread"])
        c.set_colours(self._settings["colours"])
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
        if view.typing:
            view.settle(lambda: self._settle(view, then))
        elif view.busy:
            self.updates.restart = False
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
                case _:
                    self.updates.restart = False

    def _remove(self, view: DocumentView, *, keep_folder: bool = False) -> None:
        if view not in self.views():
            return
        self._keep_place(view)
        view.release()
        if view.assistant:
            view.assistant.close()
        self._worker.request(
            "close",
            {"session": view.session},
            lambda *_: None if keep_folder else self.store.discard(view.folder),
        )
        if view is self._pair or len(self.views()) <= 2:
            self._show_beside(None)
        left_gone = self._pair is not None and self.stack.currentWidget() is view
        self.tabs.removeTab(self.views().index(view))
        self.stack.removeWidget(view)
        view.deleteLater()
        if left_gone:  # another document takes the left place, beside the same one
            self._show_beside(self._pair, left=next(v for v in self.views() if v is not self._pair))
        self._tab_changed(self.tabs.currentIndex())

    def closeEvent(self, event) -> None:
        if not self._quitting:
            for view in self.views():
                if view.busy or view.typing or view.state["dirty"]:
                    event.ignore()
                    # Settle one document, then try again until none is left.
                    self._settle(view, lambda view=view: self._settled(view))
                    return
        self._quitting = True
        for view in self.views():
            self._keep_place(view)
        open_ = [str(v.path) for v in self.views()]
        self._settings["session"] = [*open_, *(p for p in self._left if p not in open_)]
        self.speech.stop()
        self._worker.shutdown()
        if self._ocr:
            self._ocr.shutdown()
        self.ai.shutdown()
        self.store.close()
        super().closeEvent(event)
        if event.isAccepted():
            QApplication.quit()  # even if some other small window is still open

    def _settled(self, view: DocumentView) -> None:
        self._left.append(str(view.path))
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

    # ------------------------------------------------------------ the file itself
    def _rename(self, view: DocumentView) -> None:
        def ask(names: list, _payload) -> None:
            dialog = RenameDialog(view, names)
            if self._ask(dialog):
                self._rename_to(view, dialog.name)

        self._worker.request("names", {"session": view.session}, ask, self._job_failed)

    def _rename_to(self, view: DocumentView, name: str, *, back: bool = False) -> None:
        old = view.path

        def done(result: dict, _payload) -> None:
            view.path = Path(result["path"])
            self._settings.renamed(old, view.path)
            self._refresh_recent()
            self._sync()
            if not back:
                self.message.show_message(
                    "success", self.tr("Umbenannt in «{0}».").format(view.path.name),
                    (self.tr("Rückgängig"), lambda: self._rename_to(view, old.name, back=True)),
                )  # fmt: skip

        if name != old.name:
            self._worker.request(
                "rename", {"session": view.session, "name": name}, done, self._job_failed
            )

    def _rename_tab(self, index: int) -> None:
        if index >= 0:
            self.tabs.setCurrentIndex(index)
            self.actions_["rename"].trigger()

    def _tab_menu(self, pos) -> None:
        index = self.tabs.tabAt(pos)
        if index < 0:
            return
        menu = self._tab_menu_for(index)
        menu.exec(self.tabs.mapToGlobal(pos))
        menu.deleteLater()

    def _tab_menu_for(self, index: int) -> QMenu:
        before = self.current_view()
        self.tabs.setCurrentIndex(index)
        menu = QMenu(self)
        view = self.tabs.tabData(index)
        if len(self.views()) > 1 and view is not self._pair:
            menu.addAction(icon("columns-2"), self.tr("Daneben anzeigen")).triggered.connect(
                lambda: self._show_beside(view, left=before if before is not view else None)
            )
            menu.addSeparator()
        for name in ("rename", "reveal", "copy_path", None, "close_tab", "close_others"):
            if name:
                menu.addAction(self.actions_[name])
            else:
                menu.addSeparator()
        return menu

    def _reveal(self, view: DocumentView) -> None:
        if view.path.exists():
            QProcess.startDetached("explorer.exe", ["/select,", str(view.path)])
        else:
            self._job_failed("not_found", self.tr("Die Datei liegt nicht mehr an ihrem Platz."))

    # ------------------------------------------------------------ side by side
    def _side_by_side(self, on: bool) -> None:
        if not on:
            self._show_beside(None)
            return
        views, current = self.views(), self.current_view()
        if len(views) < 2 or current is None:
            self.actions_["side_by_side"].setChecked(False)
            self.message.show_message("info", self.tr("Öffnen Sie dafür ein zweites Dokument."))
            return
        at = views.index(current)
        self._show_beside(views[at + 1] if at + 1 < len(views) else views[at - 1])

    def _show_beside(self, view: DocumentView | None, left: DocumentView | None = None) -> None:
        """Show ``view`` on the right of the current document; None: one document again."""
        old = self._pair
        if (old is None) != (view is None):
            # Two documents need the room: no sidebars meanwhile, unless asked for (Ctrl+B).
            self._sidebar_for_pair = True
            self.actions_["sidebar"].setChecked(view is None and self._settings["sidebar"])
            self._sidebar_for_pair = False
        if old is not None and old is not view:
            self.beside.removeWidget(old)
            self.stack.addWidget(old)
        self._pair = view
        if view is None:
            self.beside.hide()
            self.stack.setCurrentWidget(self.current_view() or self.empty)
        else:
            if old is not view:
                self.stack.removeWidget(view)
                self.beside.addWidget(view)
            self.beside.setCurrentWidget(view)
            view.show()
            self.beside.show()
            self.panes.setSizes([1000, 1000])
            if left is None or left is view:
                left = self.current_view()
            if left is None or left is view:
                left = next(v for v in self.views() if v is not view)
            self.stack.setCurrentWidget(left)
            self.tabs.setCurrentIndex(self.views().index(left))
        self.actions_["side_by_side"].setChecked(view is not None)
        self._mark_active()
        self._sync()

    def _sync_scroll_toggled(self, on: bool) -> None:
        self._settings["sync_scroll"] = on
        self._scroll_along(self.current_view())

    def _scroll_along(self, view: DocumentView | None) -> None:
        """With «Gemeinsam blättern», the other of two documents shows the same page and place."""
        if self._pair is None or self._following or not self._sync_scroll.isChecked():
            return
        left = self.stack.currentWidget()
        if view not in (left, self._pair) or not isinstance(left, DocumentView):
            return
        other = self._pair if view is left else left
        if not view.canvas.page_count or not other.canvas.page_count:
            return
        n, y = view.canvas.top_position()
        self._following = True
        try:
            other.canvas.go_to_page(min(n, other.canvas.page_count - 1), y)
        finally:
            self._following = False

    def _mark_active(self) -> None:
        """A line above the document that the ribbon works on, while two are shown."""
        accent = theme.tokens().accent
        right = self._pair is not None and self.current_view() is self._pair
        for pane, active in ((self.stack, not right), (self.beside, right)):
            line = accent if active and self._pair is not None else "transparent"
            pane.setStyleSheet(f"QStackedWidget {{ border-top: 3px solid {line}; }}")

    def _focus_moved(self, _old, new) -> None:
        """Clicking into one of the two documents makes it the current one."""
        if self._pair is None or new is None:
            return
        for pane in (self.stack, self.beside):
            view = pane.currentWidget()
            if isinstance(view, DocumentView) and (new is view or view.isAncestorOf(new)):
                if view is not self.current_view():
                    self.tabs.setCurrentIndex(self.views().index(view))
                return

    def _close_others(self, view: DocumentView) -> None:
        for other in [v for v in self.views() if v is not view]:
            self.close_tab(self.views().index(other))

    def _change_failed(self, view: DocumentView, code: str, message: str) -> None:
        if code == "changed":
            if dialogs.confirm_overwrite(self, view.path.name):
                self.save_as(view)
            return
        if code == "locked":
            message += " " + self.tr("Mit «Speichern unter» können Sie eine Kopie sichern.")
        self.message.show_message("error", f"{view.path.name}: {message}")

    # ------------------------------------------------------------ pages
    def _step(self, step: int) -> None:
        def go(view: DocumentView) -> None:
            if view.organizing or view.reviewing:
                self._go(lambda n, _count: n + step)
            else:
                view.show_page(view.canvas.neighbour(view.page, step))

        self._with_view(go)

    def _go(self, target: Callable[[int, int], int], far: bool = False) -> None:
        def go(view: DocumentView) -> None:
            chosen = view.grid.selected_pages() if view.organizing else []
            here = chosen[0] if chosen else view.page
            self._show_page(view, target(here, view.canvas.page_count), far)

        self._with_view(go)

    @staticmethod
    def _show_page(view: DocumentView, page: int, far: bool = False) -> None:
        if view.organizing:
            view.grid.select_pages([max(0, min(page, view.canvas.page_count - 1))])
        elif far:
            view.jump(page)
        else:
            view.show_page(page)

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

    def _interleave(self, view: DocumentView) -> None:
        count = len(view.model.pages)
        if count < 2 or count % 2:
            self.message.show_message("warning", self.tr(
                "Dafür braucht es eine gerade Anzahl Seiten: zuerst alle Vorderseiten, dann alle "
                "Rückseiten. Fügen Sie die Rückseiten mit «Seiten aus PDF einfügen» hinzu."
            ))  # fmt: skip
            return
        dialog = dialogs.InterleaveDialog(self, count)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            view.change("interleave", reverse=dialog.reverse)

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

    # ------------------------------------------------------------ page layout
    def _ask(self, dialog: QDialog) -> bool:
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        dialog.finished.connect(dialog.deleteLater)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _crop(self, view: DocumentView) -> None:
        dialog = page_dialogs.CropDialog(view)
        if self._ask(dialog):
            view.change("crop", pages=dialog.chosen, margins=dialog.margins)

    def _turn(self, view: DocumentView) -> None:
        dialog = TurnDialog(view)
        if self._ask(dialog):
            view.change("turn", pages=dialog.chosen, angle=dialog.angle)

    def _page_size(self, view: DocumentView) -> None:
        dialog = page_dialogs.PageSizeDialog(view)
        if self._ask(dialog):
            view.change("resize", pages=dialog.chosen, **dialog.value())

    def _repeat(self, view: DocumentView, role: str) -> None:
        dialog = page_dialogs.RepeatDialog(view, role)
        if self._ask(dialog):
            view.change("repeat", pages=dialog.chosen, role=role, items=dialog.items,
                        start=dialog.start.value())  # fmt: skip

    # ------------------------------------------------------------ print and export
    def _print(self, view: DocumentView) -> None:
        from .printing import PrintDialog

        dialog = PrintDialog(view)
        if self._ask(dialog):
            dialog.run(
                lambda: self.message.show_message(
                    "success",
                    self.tr("«{0}» wurde an den Drucker gesendet.").format(view.path.name),
                ),
                self._job_failed,
            )

    def _job_failed(self, _code: str, message: str) -> None:
        self.message.show_message("error", message)

    def _made(self, text: str, folder: Path) -> None:
        self.message.show_message("success", text, (
            self.tr("Ordner öffnen"),
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))),
        ))  # fmt: skip

    def _target(self, title: str, name: Path, kinds: str) -> Path | None:
        """Where to write a new file; never over a document that is open."""
        chosen, _ = QFileDialog.getSaveFileName(self, title, str(name), kinds)
        if not chosen:
            return None
        path = Path(chosen).resolve()
        if path.suffix.lower() != name.suffix.lower():
            path = path.with_name(path.name + name.suffix)
        return None if self._is_open([path]) else path

    def _is_open(self, paths: list[Path]) -> bool:
        taken = {v.path for v in self.views()} & set(paths)
        for path in taken:
            self.message.show_message(
                "error", self.tr("{0} ist geöffnet und wird nicht überschrieben.").format(path.name)
            )
        return bool(taken)

    def _folder_for(self, view: DocumentView, names: list[str]) -> list[Path] | None:
        """Paths in a folder the user picks, after asking about files that exist."""
        folder = QFileDialog.getExistingDirectory(
            self, self.tr("Ordner für die neuen Dateien"), str(view.path.parent)
        )
        if not folder:
            return None
        paths = [(Path(folder) / n).resolve() for n in names]
        if self._is_open(paths):
            return None
        there = [p for p in paths if p.exists()]
        if there and not dialogs.confirm_replace(self, [p.name for p in there]):
            return None
        return paths

    def _run_jobs(self, title: str, jobs: list, done: Callable[[list], None]) -> None:
        JobRun(self, self._worker, title, jobs, done, self._job_failed)

    def _export(self, view: DocumentView) -> None:
        dialog = page_dialogs.ExportDialog(view)
        if not self._ask(dialog):
            return
        kind, pages, stem = dialog.kind, dialog.chosen, view.path.stem
        if kind in ("pdf", "txt", "docx"):
            name = f"{stem} {self.tr('Auszug')}.pdf" if kind == "pdf" else f"{stem}.{kind}"
            filters = {"pdf": _PDF_FILTER, "txt": self.tr("Textdateien (*.txt)"),
                       "docx": self.tr("Word-Dokumente (*.docx)")}[kind]  # fmt: skip
            path = self._target(self.tr("Exportieren"), view.path.with_name(name), filters)
            if not path:
                return
            op = {"pdf": "extract", "txt": "export_text", "docx": "export_word"}[kind]

            def written(results: list) -> None:
                if kind == "txt" and not results[0]["chars"]:
                    self.message.show_message(
                        "warning", self.tr("Diese Seiten enthalten keinen Text, nur Bilder.")
                    )
                elif kind == "docx" and results[0]["drawings"]:
                    self._made(
                        self.tr("Exportiert: {0}. Einige Zeichnungen fehlen darin.").format(
                            path.name
                        ),
                        path.parent,
                    )
                else:
                    self._made(self.tr("Exportiert: {0}").format(path.name), path.parent)

            jobs = [(op, {"session": view.session, "pages": pages, "path": str(path)})]
            self._run_jobs(self.tr("Wird exportiert …"), jobs, written)
            return
        digits = len(str(len(view.model.pages)))
        names = [f"{stem} {n + 1:0{digits}}.{kind}" for n in pages]
        if paths := self._folder_for(view, names):
            jobs = [
                ("export_image", {"session": view.session, "page": n, "path": str(p),
                                  "dpi": dialog.dpi.currentData()})
                for n, p in zip(pages, paths, strict=True)
            ]  # fmt: skip
            self._run_jobs(
                self.tr("Wird exportiert …"), jobs,
                lambda r: self._made(
                    self.tr("{0} Bilder exportiert.").format(len(r)), paths[0].parent
                ),
            )  # fmt: skip

    def _split(self, view: DocumentView) -> None:
        def ask(outline: list, _payload) -> None:
            dialog = page_dialogs.SplitDialog(view, outline)
            if not self._ask(dialog):
                return
            if paths := self._folder_for(view, [f"{name}.pdf" for name, _ in dialog.parts]):
                jobs = [
                    ("extract", {"session": view.session, "pages": pages, "path": str(p)})
                    for (_, pages), p in zip(dialog.parts, paths, strict=True)
                ]
                self._run_jobs(
                    self.tr("Wird aufgeteilt …"), jobs,
                    lambda r: self._made(
                        self.tr("{0} Dateien erstellt.").format(len(r)), paths[0].parent
                    ),
                )  # fmt: skip

        self._worker.request("outline", {"session": view.session}, ask, self._job_failed)

    def merge(self, paths: list[Path] | None = None) -> None:
        """Join PDFs into a new file and open it."""
        if paths is None:
            paths = [v.path for v in self.views() if not v.state["dirty"]]
        if not paths:
            names, _ = QFileDialog.getOpenFileNames(
                self, self.tr("PDFs zum Zusammenführen wählen"), "", _PDF_FILTER
            )
            paths = [Path(n) for n in names]
            if not paths:
                return
        dialog = page_dialogs.MergeDialog(self, paths)
        if not self._ask(dialog):
            return
        chosen = dialog.paths()
        name = chosen[0].with_name(self.tr("Zusammengeführt") + ".pdf")
        path = self._target(self.tr("Speichern unter"), name, _PDF_FILTER)
        if not path or path in chosen:
            return
        job = ("merge", {"items": [{"path": str(p)} for p in chosen], "path": str(path)})
        self._run_jobs(self.tr("Wird zusammengeführt …"), [job], lambda _r: self.open_path(path))

    def new_document(self) -> None:
        dialog = dialogs.BlankPageDialog(self, (210 * dialogs.MM, 297 * dialogs.MM), new=True)
        if not self._ask(dialog):
            return
        path = self._target(
            self.tr("Neues Dokument"), self._documents() / f"{self.tr('Neues Dokument')}.pdf",
            _PDF_FILTER,
        )  # fmt: skip
        if path:
            w, h, _ = dialog.values()
            self._create(path, {"size": [w, h]})

    def images_to_pdf(self, images: list[Path] | None = None) -> None:
        if not images:
            names, _ = QFileDialog.getOpenFileNames(
                self, self.tr("Bilder wählen"), "", self.tr("Bilder (*.png *.jpg *.jpeg)")
            )
            images = [Path(n) for n in names]
        if not images:
            return
        dialog = dialogs.ImagePagesDialog(self, len(images))
        if not self._ask(dialog):
            return
        name = images[0].with_name(f"{images[0].stem}.pdf")
        if path := self._target(self.tr("Speichern unter"), name, _PDF_FILTER):
            self._create(path, {"size": dialog.size(), "images": [str(i) for i in images]})

    def _create(self, path: Path, args: dict) -> None:
        job = ("create", {"path": str(path), **args})
        self._run_jobs(self.tr("Wird erstellt …"), [job], lambda _r: self.open_path(path))

    @staticmethod
    def _documents() -> Path:
        place = QStandardPaths.StandardLocation.DocumentsLocation
        return Path(QStandardPaths.writableLocation(place))

    # ------------------------------------------------------------ text recognition
    def _recogniser(self) -> WorkerClient:
        """Its own process, started when it is first needed."""
        if self._ocr is None:
            self._ocr = WorkerClient(self, target=ocr_server.run)
        return self._ocr

    def _offer_ocr(self, view: DocumentView) -> None:
        def answer(found: dict, _payload) -> None:
            view.scanned = found["scanned"]
            if found["scanned"] and view is self.current_view() and not self.message.isVisible():
                self.message.show_message(
                    "info",
                    self.tr("Das ist ein Scan. Soll der Text durchsuchbar und kopierbar werden?"),
                    (self.tr("Text erkennen"), lambda: self._recognise(view, view.model.pages)),
                )
                self._hint = (view, self.message.text())

        state = view.state
        if state["signed"]:
            self._check_signatures(view)
        elif state.get("invoice"):
            self.message.show_message(
                "info",
                self.tr("Diese Rechnung enthält eine E-Rechnung zum Einlesen in die Buchhaltung."),
                (self.tr("Anzeigen"), lambda: self._e_invoice(view)),
            )
            self._hint = (view, self.message.text())
        elif state["form"] and not state["unfillable"]:
            self.message.show_message(
                "info",
                self.tr("Das ist ein Formular. Klicken Sie auf ein Feld, um es auszufüllen."),
                (self.tr("Erstes Feld (F4)"), lambda: self._fill(view)),
            )
            self._hint = (view, self.message.text())
        elif not view.state["blocked"]:
            args, group = {"session": view.session}, f"outline:{view.session}"
            self._worker.request("looks_scanned", args, answer, priority=9, group=group)

    def _set_language(self, code: str) -> None:
        self._settings["language"] = code
        self.message.show_message("info", self.tr(
            "Die neue Sprache gilt ab dem nächsten Start des Programms."
        ))  # fmt: skip

    def _check_signatures(self, view: DocumentView, then=None) -> None:
        """Say what the signatures are worth, as soon as a signed document is open."""

        def found(items: list[dict], _payload) -> None:
            if then:
                then(items)
            elif view is self.current_view():
                severity, text = summary(items)
                self.message.show_message(
                    severity, text, (self.tr("Details"), lambda: self._show_signatures(view))
                )
                self._hint = (view, self.message.text())

        def failed(_code: str, message: str) -> None:
            if then:
                self.message.show_message("error", message)

        args, group = {"session": view.session}, f"signatures:{view.session}"
        self._worker.request("signatures", args, found, failed, priority=9, group=group)

    def _show_signatures(self, view: DocumentView) -> None:
        self._check_signatures(view, then=lambda items: SignaturesDialog(self, items).exec())

    def _recognise(self, view: DocumentView, pages: list[dict]) -> None:
        if view.state["blocked"]:
            self.message.show_message("error", view.state["blocked"])
            return
        self.message.hide()
        view.recognition.start(pages)
        self.ribbon.set_tab("ocr")
        view.set_reviewing(True)

    def _recognise_area(self, view: DocumentView, page: int, box: list[float]) -> None:
        self.message.hide()
        view.recognition.start_area(view.model.pages[page], box)
        view.canvas.go_to_page(page)
        view.set_reviewing(True)
        self._sync()

    def _accept_ocr(self, view: DocumentView) -> None:
        pages = view.recognition.found(view.model.pages)
        if not pages or view.busy:
            return

        def done(_result: dict) -> None:
            view.scanned = False
            self._end_review(view)
            self.message.show_message(
                "success", self.tr("Der Text lässt sich jetzt suchen, markieren und kopieren.")
            )

        view.change("ocr", pages=pages, then=done)

    def _end_review(self, view: DocumentView) -> None:
        view.recognition.clear()
        view.set_reviewing(False)
        view.canvas.setFocus()

    def _upright(self, view: DocumentView, page: int, turn: int) -> None:
        def done(_result: dict) -> None:
            view.recognition.start([view.model.pages[page]])

        view.change("rotate", pages=[page], degrees=turn, then=done)

    def _remove_ocr(self, view: DocumentView) -> None:
        view.change("ocr", pages=[[n, []] for n in range(len(view.model.pages))])

    def _clean_scan(self, view: DocumentView) -> None:
        def examined(found: list) -> None:
            if not any(f["angle"] or f["blank"] or f["grey"] for f in found):
                scans = any(f["scan"] for f in found)
                self.message.show_message("info", (
                    self.tr("Hier gibt es nichts aufzuräumen: Die Seiten liegen gerade.")
                    if scans else self.tr("Dieses Dokument enthält keine Scans.")
                ))  # fmt: skip
                return
            dialog = CleanDialog(view, found)
            if not self._ask(dialog):
                return
            pages, drop = dialog.values()

            def done(_result: dict) -> None:
                self.message.show_message(
                    "success", self.tr("Der Scan ist aufgeräumt."),
                    (self.tr("Rückgängig"), lambda: view.change("undo")),
                )  # fmt: skip

            view.change("clean", pages=pages, drop=drop, then=done)

        jobs = [("scan_check", {"session": view.session, "page": n})
                for n in range(view.canvas.page_count)]  # fmt: skip
        self._run_jobs(self.tr("Seiten werden geprüft …"), jobs, examined)

    # ------------------------------------------------------------ smaller files
    def _shrink(self, view: DocumentView) -> None:
        dialog = ShrinkDialog(view)
        name = view.path.with_name(f"{view.path.stem} {self.tr('klein')}.pdf")
        drop = ("optimise_drop", {"session": view.session})
        if not self._ask(dialog) or not (
            path := self._target(self.tr("Kleinere Kopie speichern"), name, _PDF_FILTER)
        ):
            self._worker.request(*drop, lambda *_: None)
            return
        before, after = dialog.result_text()
        text = self.tr("{0} gespeichert: {1} statt {2}").format(path.name, after, before)
        save = {"session": view.session, "level": dialog.level, "path": str(path)}
        self._run_jobs(
            self.tr("Wird gespeichert …"), [("optimise_save", save), drop],
            lambda _r: self._made(text, path.parent),
        )  # fmt: skip

    def _rebuild(self, view: DocumentView) -> None:
        name = view.path.with_name(f"{view.path.stem} {self.tr('neu')}.pdf")
        drop = ("rebuild_drop", {"session": view.session})
        if not self._ask(RebuildDialog(view)) or not (
            path := self._target(self.tr("Neues PDF speichern"), name, _PDF_FILTER)
        ):
            self._worker.request(*drop, lambda *_: None)
            return
        save = {"session": view.session, "path": str(path)}
        self._run_jobs(
            self.tr("Wird gespeichert …"), [("rebuild_save", save), drop],
            lambda _r: self.open_path(path),
        )  # fmt: skip

    # ------------------------------------------------------------ many files
    def batch(self, paths: list[Path] = ()) -> None:
        work = Batch(self._worker, self._recogniser, self.store)
        self._ask(BatchDialog(self, work, list(paths)))

    # ------------------------------------------------------------ tables
    def _table(self, view: DocumentView) -> None:
        if not view.layer.area:
            self._pick_tool("area")
            self.message.show_message(
                "info", self.tr("Ziehen Sie einen Rahmen um die Tabelle, dann «Als Tabelle».")
            )
            return
        n, box = view.layer.area
        self._ask(TableDialog(self, view, n, list(box)))

    # ------------------------------------------------------------ comparing
    def _compare(self, view: DocumentView) -> None:
        dialog = ChooseDialog(self, self.views(), view)
        if not self._ask(dialog):
            return
        old, new = dialog.paths()

        def show() -> None:
            by_path = {v.path: v for v in self.views()}
            self._ask(CompareDialog(self, by_path[old], by_path[new]))

        self._waiting_for = ({old, new}, show)
        for path in (old, new):
            self.open_path(path)
        self._opened()

    def _help(self) -> None:
        HelpDialog(self, self.actions_, self._keys_changed).exec()

    def _keys_changed(self) -> None:
        self._settings["keys"] = self.actions_.own()

    def _read_aloud(self, view: DocumentView) -> None:
        self.speech.stop() if self.speech.active else self.speech.start(view)
        self._sync()

    def _codes(self, view: DocumentView) -> None:
        def done(found: list) -> None:
            if found:
                self._ask(CodesDialog(self, found))
            else:
                self.message.show_message("info", self.tr("Hier ist kein lesbarer QR-Code."))

        self._search = CodeSearch(self, view, done)

    def _e_invoice(self, view: DocumentView) -> None:
        if not view.state.get("invoice"):
            self.message.show_message("info", self.tr("Dieses PDF enthält keine E-Rechnung."))
            return
        self._worker.request(
            "e_invoice", {"session": view.session},
            lambda found, _p: self._ask(EInvoiceDialog(self, found)), self._job_failed, priority=1,
        )  # fmt: skip

    def _qr_create(self, view: DocumentView) -> None:
        """Ask first whether the bill fits on the page in view, so the dialog can say so."""
        page = view.canvas.current_page

        def ask(result: dict, _payload) -> None:
            dialog = QrBillDialog(self, self._settings, page, result["room"])
            if dialog.exec() == QDialog.DialogCode.Accepted:
                order = asdict(dialog.order())
                view.change("qr_bill", page=page, order=order, new_page=dialog.on_new_page)

        self._worker.request(
            "qr_room", {"session": view.session, "page": page}, ask, self._job_failed, priority=1
        )

    def _start(self, name: str) -> None:
        """A command of the home page; «with:…» needs a document first."""
        if not name.startswith("with:"):
            self.actions_[name].trigger()
            return
        action = self.actions_[name.removeprefix("with:")]
        chosen, _ = QFileDialog.getOpenFileName(
            self, self.tr("PDF wählen: {0}").format(action.iconText()), "", _PDF_FILTER
        )
        if chosen:
            path = Path(chosen).resolve()

            def go() -> None:
                self.message.hide()
                if action.objectName() == "sign":
                    self.ribbon.set_tab("edit")
                action.trigger()

            self._waiting_for = ({path}, lambda: QTimer.singleShot(0, go))
            self.open_path(path)

    def _opened(self) -> None:
        """Go on with what needed several documents, once they are all open."""
        if self._waiting_for and self._waiting_for[0] <= {v.path for v in self.views()}:
            (_, then), self._waiting_for = self._waiting_for, None
            then()

    # ------------------------------------------------------------ forms
    def _fill(self, view: DocumentView) -> None:
        if self.ribbon.tab != "start":
            self.ribbon.set_tab("start")
        self._pick_tool("select")
        if not view.state["form"]:  # a form as printed: offer its empty places
            view.canvas.set_blank_mode(True)
            self.message.show_message("info", self.tr(
                "Leere Linien und Kästchen sind blau markiert. Klicken und schreiben, Tab "
                "springt zur nächsten Stelle. Was Sie eintragen, wird Text im PDF."
            ))  # fmt: skip
        view.layer.first_field()

    def _nothing_to_fill(self, view: DocumentView) -> None:
        view.canvas.set_blank_mode(False)
        self.message.show_message("info", self.tr(
            "Hier wurde nichts zum Ausfüllen gefunden. Mit «Text» schreiben Sie an jede Stelle, "
            "mit «Ankreuzen» setzen Sie Häkchen."
        ))  # fmt: skip

    def _flatten(self, view: DocumentView) -> None:
        def done(_result: dict) -> None:
            self.message.show_message(
                "success",
                self.tr("Die Felder sind jetzt fester Teil der Seiten."),
                (self.tr("Rückgängig"), lambda: view.change("undo")),
            )

        view.change("flatten", then=done)

    def _make_form(self, view: DocumentView) -> None:
        """Real fields on the empty places, so that the form can be filled anywhere."""

        def done(result: dict) -> None:
            made = result.get("made") or {}
            view.canvas.set_blank_mode(False)
            text = self.tr("{0} Formularfelder erstellt. Sie lassen sich jetzt in jedem "
                           "PDF-Programm ausfüllen.").format(made.get("fields", 0))  # fmt: skip
            if made.get("turned"):
                text += " " + self.tr("Quer gedrehte Seiten wurden ausgelassen.")
            self.message.show_message(
                "success", text, (self.tr("Rückgängig"), lambda: view.change("undo"))
            )
            view.layer.first_field()

        view.change("make_form", then=done)

    # ------------------------------------------------------------ marked area
    def _copy_area_text(self, view: DocumentView) -> None:
        text = view.canvas.text_in(*view.layer.area)
        if text:
            QGuiApplication.clipboard().setText(text)
            return
        n, box = view.layer.area  # a picture: read it

        def seen(info: dict, data) -> None:
            size = {k: info[k] for k in ("w", "h", "stride")}
            self._recogniser().request(
                "recognise", size, read, self._job_failed, timeout_ms=180_000, payload=data
            )

        def read(found: dict, _payload) -> None:
            lines: dict[int, list[str]] = {}
            for word in found["words"]:
                lines.setdefault(word["l"], []).append(word["t"])
            if lines:
                text = "\n".join(" ".join(words) for words in lines.values())
                QGuiApplication.clipboard().setText(text)
                self.message.show_message(
                    "success", self.tr("Text erkannt und kopiert. Bitte auf Fehler prüfen.")
                )
            else:
                self.message.show_message("info", self.tr("In diesem Bereich ist kein Text."))

        self.message.show_message("info", self.tr("Der Text wird erkannt …"))
        args = {"session": view.session, "page": n, "clip": list(box)}
        self._worker.request("ocr_image", args, seen, self._job_failed)

    def _area_image(self, view: DocumentView, use: Callable[[QImage], None]) -> None:
        n, box = view.layer.area
        dpi = 200
        clip = [round(v * dpi / 72) for v in box]

        def ready(info: dict, data) -> None:
            use(QImage(data, info["w"], info["h"], info["stride"],
                       QImage.Format.Format_RGB888).copy())  # fmt: skip

        self._worker.request(
            "render", {"session": view.session, "page": n, "scale": dpi / 72, "clip": clip},
            ready, self._job_failed, priority=2,
        )  # fmt: skip

    def _save_area(self, view: DocumentView) -> None:
        name = view.path.with_name(f"{view.path.stem} {self.tr('Ausschnitt')}.png")
        path = self._target(self.tr("Ausschnitt speichern"), name, self.tr("PNG-Bild (*.png)"))

        def save(image: QImage) -> None:
            if image.save(str(path)):
                self._made(self.tr("Gespeichert: {0}").format(path.name), path.parent)
            else:
                self._job_failed("io", self.tr("Die Datei konnte nicht geschrieben werden."))

        if path and view.layer.area:
            self._area_image(view, save)

    def _cut_area(self, view: DocumentView) -> None:
        if not view.layer.area or view.busy:
            return
        if view.state["blocked"]:
            self._job_failed("protected", view.state["blocked"])
            return
        n, box = view.layer.area
        text = view.canvas.text_in(n, box)
        rect = view.canvas.to_display(n).inverted().apply_rect(tuple(box))
        dialog = page_dialogs.CutDialog(view, n, list(box), list(rect))
        if not self._ask(dialog):
            return

        def use(image: QImage) -> None:  # copied first: it is gone afterwards
            mime = QMimeData()
            mime.setImageData(image)
            if text:
                mime.setText(text)
            QGuiApplication.clipboard().setMimeData(mime)
            view.layer.ask(n, "cut", {"rect": list(rect)})

        self._area_image(view, use)
        view.layer.set_area(None)

    # ------------------------------------------------------------ editing
    def _mark(self, view: DocumentView, kind: str) -> None:
        if not view.layer.mark(kind):
            if self._tool != "select":
                self._set_tool("select")
            self.message.show_message(
                "info", self.tr("Bitte zuerst den Text auswählen, der markiert werden soll.")
            )

    def _choose_image(self, view: DocumentView, use: Callable[[str], None]) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self, self.tr("Bild wählen"), str(view.path.parent),
            self.tr("Bilder (*.png *.jpg *.jpeg)"),
        )  # fmt: skip
        if name:
            use(name)

    def _replace_image(self, view: DocumentView) -> None:
        self._choose_image(view, view.layer.replace_image)

    def _copy(self, view: DocumentView) -> None:
        if objects := view.layer.copy():
            mime = QMimeData()
            mime.setData(OBJECT_MIME, json.dumps([view.session, objects]).encode())
            QGuiApplication.clipboard().setMimeData(mime)
        elif view.layer.area:
            self._copy_area_text(view)
        else:
            view.canvas.copy_selection()

    def _paste(self, view: DocumentView) -> None:
        mime = QGuiApplication.clipboard().mimeData()
        if mime is None:
            return
        if mime.hasFormat(OBJECT_MIME):
            session, objects = json.loads(mime.data(OBJECT_MIME).data())
            if session != view.session:
                self.message.show_message(
                    "info", self.tr("Objekte lassen sich nur im selben Dokument einfügen.")
                )
                return
            self._to_edit(view)
            view.layer.paste(objects)
        elif mime.hasFormat(PAGE_MIME):
            self._paste_pages(view)
        elif mime.hasImage():
            self._to_edit(view)
            path = view.folder / f"clipboard-{uuid.uuid4().hex[:8]}.png"
            if QGuiApplication.clipboard().image().save(str(path)):
                view.layer.paste_image(str(path))
        elif text := mime.text().strip():
            self._to_edit(view)
            view.layer.paste_text(text)

    def _to_edit(self, view: DocumentView) -> None:
        if view.layer.tool != "edit":
            self._set_tool("edit")

    def _use_stamp(self, text: str) -> None:
        for view in self.views():
            view.layer.style["stamp"] = text
        self._set_tool("stamp")

    def _use_tick(self, kind: str) -> None:
        for view in self.views():
            view.layer.style["tick"] = kind
        self._set_tool("tick")

    def _use_field_kind(self, kind: str) -> None:
        for view in self.views():
            view.canvas.design.kind = kind
        self._field_kinds[kind].setChecked(True)
        self._set_tool("form_fields")

    def _use_measure(self, kind: str) -> None:
        for view in self.views():
            view.canvas.measure.kind = kind
            view.canvas.measure.finish()
        self._measure_kinds[kind].setChecked(True)
        self._set_tool("measure")
        hints = {
            "length": self.tr("Ziehen Sie eine Linie von Punkt zu Punkt."),
            "path": self.tr("Klicken Sie die Punkte nacheinander an, Doppelklick beendet."),
            "area": self.tr("Klicken Sie die Ecken an, Doppelklick oder Klick auf den ersten "
                            "Punkt schliesst die Fläche."),
            "angle": self.tr("Klicken Sie auf einen Schenkel, den Scheitel und den anderen Schenkel."),
        }  # fmt: skip
        self.message.show_message("info", hints[kind])

    def _keep_measurements(self, view: DocumentView, items: list) -> None:
        """Write measurements into the document as annotations, one page at a time."""
        layer = view.canvas.measure
        by_page: dict[int, list] = {}
        for m in items:
            by_page.setdefault(m.page, []).append(m)
        colour = MEASURE_COLOUR.name()
        for page, ms in sorted(by_page.items()):
            wanted = [{k: v for k, v in w.items() if k != "page"} for w in layer.wanted(ms)]

            def done(_made, ms=ms) -> None:
                for m in ms:
                    layer.remove(m)
                count = len(ms)
                self.message.show_message(
                    "info",
                    self.tr("Messung ins PDF übernommen. Sie ist jetzt ein Kommentar, den jedes "
                            "PDF-Programm zeigt.") if count == 1 else
                    self.tr("{0} Messungen ins PDF übernommen.").format(count),
                )  # fmt: skip

            view.edit(page, "measure", {"items": wanted, "colour": colour}, then=done)

    def _set_scale(self) -> None:
        if not (view := self.current_view()):
            return
        layer = view.canvas.measure
        dialog = dialogs.ScaleDialog(
            self, layer.scale_at(view.canvas.current_page)[0], layer.last_length()
        )
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.scale:
            layer.set_scale(dialog.scale)
            self._set_tool("measure")
            self._sync()

    def _own_stamp(self) -> None:
        text, ok = QInputDialog.getText(self, self.tr("Stempel"), self.tr("Text des Stempels:"))
        if ok and text.strip():
            self._use_stamp(text.strip()[:60])

    def _stored_ink(self, key: str) -> list | None:
        """Drawn strokes and their height / width, or ["image", path, height / width]."""
        stored = self._settings[key]
        if len(stored) == 2:
            return stored
        if len(stored) == 3 and stored[0] == "image":
            picture = self._settings.folder / INK_FILES[key]
            return ["image", str(picture), stored[2]] if picture.is_file() else None
        return None

    def _signature(self) -> list | None:
        return self._stored_ink("signature")

    def _sign(self) -> None:
        if self._signature() or self._new_signature():
            self._set_tool("sign")
        else:
            self._base_tool()

    def _new_signature(self, key: str = "signature") -> bool:
        """Draw, type or photograph the signature, or the initials when ``key`` says so."""
        dialog = dialogs.SignatureDialog(self, initials=key == "initials")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        value = dialog.value()
        if isinstance(value, QImage):
            picture = self._settings.folder / INK_FILES[key]
            picture.parent.mkdir(parents=True, exist_ok=True)
            if not value.save(str(picture), "PNG"):
                self.message.show_message(
                    "error", self.tr("Die Unterschrift liess sich nicht speichern.")
                )
                return False
            value = ["image", INK_FILES[key], value.height() / value.width()]
        self._settings[key] = value
        if key == "initials":
            return True
        for view in self.views():
            view.layer.signature = self._signature()
        self._set_tool("sign")
        return True

    def _initials_everywhere(self, view: DocumentView) -> None:
        """The initials in a corner of every page, as contracts often want them."""
        if not (self._stored_ink("initials") or self._new_signature("initials")):
            return
        stored = self._stored_ink("initials")
        count = len(view.model.pages)
        dialog = dialogs.InitialsDialog(self, count)
        if stored is None or dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width = dialog.width_mm.value() * dialogs.MM
        if stored[0] == "image":
            obj = {"type": "image", "path": stored[1], "ratio": stored[2]}
        else:
            obj = {"type": "ink", "points": stored[0], "stroke": "#10306e",
                   "width": max(0.8, width / 90), "ratio": stored[1]}  # fmt: skip
        pages = list(range(count - 1 if dialog.skip_last.isChecked() else count))
        view.change("every_page", pages=pages, obj=obj, width=width, corner=dialog.corner)

    # ------------------------------------------------------------ navigation
    def _search_files(self) -> None:
        from .file_search import FileSearchDialog

        if self._file_search is None:
            view = self.current_view()
            folder = view.path.parent if view else self._documents()
            documents = lambda: [(v.session, v.path.name) for v in self.views()]  # noqa: E731
            self._file_search = FileSearchDialog(self, self._worker, documents, folder)
            self._file_search.open_hit.connect(self._show_hit)
        dialog = self._file_search
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.field.setFocus()
        dialog.field.selectAll()

    def _show_hit(self, where, page: int, query: str) -> None:
        """Open a hit of the file search, on its page, with the query marked."""
        target = next((v for v in self.views() if where in (v.session, v.path)), None)
        if target is None:
            self.open_path(Path(where))
        else:
            self.tabs.setCurrentIndex(self.views().index(target))
        until = time.monotonic() + 20

        def ready() -> None:
            view = target or next((v for v in self.views() if v.path == Path(where).resolve()),
                                  None)  # fmt: skip
            if view is None or not view.canvas.page_count:
                if time.monotonic() < until:
                    QTimer.singleShot(100, ready)
                return
            view.canvas.go_to_page(min(page, view.canvas.page_count - 1))
            view.search.field.setText(query)
            view.search.open_search()

        ready()

    def _find(self, view: DocumentView) -> None:
        self._organize(False)
        view.search.open_search()

    def _replace(self, view: DocumentView) -> None:
        self._organize(False)
        view.search.open_search(replace=True)

    def _replace_all(self, view: DocumentView, query, replacement, case, words) -> None:
        dialog = ReplaceDialog(view, query, replacement, case, words)
        dialog.exec()
        if dialog.replaced:
            self.message.show_message(
                "success", self.tr("{0} Stellen ersetzt.").format(dialog.replaced),
                (self.tr("Rückgängig"), lambda: view.change("undo")),
            )  # fmt: skip

    def _follow(self, view: DocumentView, link: dict) -> None:
        if "page" in link:
            view.jump(link["page"], link["y"])
            return
        url = QUrl(link.get("uri", ""))
        if url.scheme().lower() not in ("http", "https", "mailto"):
            self.message.show_message(
                "info", self.tr("Dieser Link wird aus Sicherheitsgründen nicht geöffnet.")
            )
        elif dialogs.confirm_link(self, url):
            QDesktopServices.openUrl(url)

    def _show_comments(self, view: DocumentView) -> None:
        self.actions_["sidebar"].setChecked(True)
        view.side.select(2)

    def _show_attachments(self, view: DocumentView) -> None:
        self.actions_["sidebar"].setChecked(True)
        view.side.select(ATTACHMENTS)

    def _attach(self, view: DocumentView) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, self.tr("Dateien zum Anhängen wählen"), str(view.path.parent)
        )
        if names:
            view.change("attach", paths=names)

    def _save_attachment(self, view: DocumentView, entry: dict) -> None:
        # The name comes from the document: only its last part counts.
        last = entry["name"].replace(chr(92), "/").rpartition("/")[2]
        start = view.path.with_name(page_dialogs.safe_name(last or "Anhang"))
        path = self._target(self.tr("Anhang speichern"), start, self.tr("Alle Dateien (*)"))
        if path:
            args = {"session": view.session, "key": entry["key"], "path": str(path)}
            self._worker.request(
                "attachment_save", args,
                lambda *_: self._made(self.tr("Gespeichert: {0}").format(path.name), path.parent),
                self._job_failed,
            )  # fmt: skip

    def _keep_place(self, view: DocumentView) -> None:
        if view.canvas.page_count:
            page, y = view.canvas.place()
            number = [p["id"] for p in view.model.pages].index(page)
            c = view.canvas
            self._settings.set_place(view.path, number, y, c.fit or c.zoom)

    def _restore_place(self, view: DocumentView) -> None:
        place = self._settings.place(view.path)
        if view not in self.views() or not place or place[0] >= view.canvas.page_count:
            return
        page, y, zoom = place
        if isinstance(zoom, str):
            view.canvas.set_fit(zoom)
        elif zoom is not None:
            view.canvas.set_zoom(zoom)
        view.canvas.go_to_page(page, y)
        if page >= 3 and view is self.current_view() and not self.message.isVisible():
            self.message.show_message(
                "info", self.tr("Weiter auf Seite {0}.").format(page + 1),
                (self.tr("Zum Anfang"), lambda: view.canvas.go_to_page(0)),
            )  # fmt: skip

    def _session(self) -> list[Path]:
        """What was open last time. Network drives may be slow, so they are not asked."""
        paths = [Path(p) for p in self._settings["session"] if isinstance(p, str)]
        return [p for p in paths if p.drive[1:] == ":" and p.is_file()]

    def _refresh_session(self) -> None:
        self.empty.set_session(self._session())

    def _resume(self) -> None:
        for path in self._session():
            self.open_path(path)

    def _cycle(self, step: int) -> None:
        if n := self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % n)

    def _tab_changed(self, index: int) -> None:
        self.speech.stop()
        view = self.tabs.tabData(index) if index >= 0 else None
        owner, text = self._hint
        if owner is not view and self.message.text() == text:
            self.message.hide()  # it was about the other document
        if view is not self._pair:
            self.stack.setCurrentWidget(view or self.empty)
        self._mark_active()
        if view:
            view.set_organizing(self.ribbon.tab == "pages")
            view.set_reviewing(self.ribbon.tab == "ocr" and view.recognition.active)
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
            self.tr("Die PDF-Verarbeitung startet nicht mehr. Bitte PDF Unleashed neu öffnen."),
        )

    # ------------------------------------------------------------ setup
    def start_updates(self, data: Path) -> None:
        if version := self.updates.start(data):
            self.message.show_message(
                "success",
                self.tr("PDF Unleashed wurde auf Version {0} aktualisiert.").format(version),
                (self.tr("Was ist neu?"), self.updates.show_news),
            )

    def finish_updates(self) -> None:
        self.updates.finish([p for p in map(Path, self._settings["session"]) if p.is_file()])

    def offer_setup(self) -> None:
        """Once, and only in the downloaded portable folder."""
        if setup.portable_root() and not setup.is_installed() and not self._settings["asked"]:
            self._settings["asked"] = True
            self.message.show_message(
                "info",
                self.tr("PDF Unleashed im Startmenü und unter «Öffnen mit» anzeigen?"),
                (self.tr("Einrichten …"), self._setup),
            )

        elif (
            setup.runs_installed() and not self._settings["asked_default"]
            and not setup.is_default()
        ):  # fmt: skip
            self._settings["asked_default"] = True
            self.message.show_message(
                "info",
                self.tr("PDF-Dateien immer mit PDF Unleashed öffnen?"),
                (self.tr("Als Standard wählen …"), self._choose_default),
            )

    def _choose_default(self) -> None:
        """Windows leaves this choice to the user alone; we open the page and watch for it."""
        self.message.show_message(
            "info",
            self.tr("In den Windows-Einstellungen: bei «.pdf» auf das bisherige Programm klicken, "
                    "dann «PDF Unleashed» wählen."),
        )  # fmt: skip
        self._choosing_default = True
        QDesktopServices.openUrl(QUrl(setup.DEFAULTS_PAGE))

    def _default_chosen(self) -> None:
        if self._choosing_default and setup.is_default():
            self._choosing_default = False
            self.message.show_message(
                "success", self.tr("PDF-Dateien öffnen sich jetzt mit PDF Unleashed.")
            )

    _choosing_default = False

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._default_chosen()

    def _setup(self) -> None:
        root = setup.portable_root()
        if not root or not confirm_install(self):
            return

        def finished(problem: str) -> None:
            if problem:
                self.message.show_message("error", problem)
                return
            self.message.show_message(
                "success",
                self.tr("Eingerichtet. Sie finden PDF Unleashed jetzt im Startmenü."),
                (self.tr("Als Standard wählen …"), self._choose_default),
            )  # fmt: skip

        installer = Installer(self, root)
        installer.finished.connect(finished)
        installer.start()

    # ------------------------------------------------------------ state
    _tool = "select"

    def _set_tool(self, tool: str) -> None:
        if tool != "select":  # the empty places of a form are offered while reading only
            for view in self.views():
                view.canvas.set_blank_mode(False)
        self._tool = tool
        self.actions_["edit_tool" if tool == "edit" else tool].setChecked(True)
        if tool not in TAB_TOOLS[self.ribbon.tab]:
            tabs = ("start", "edit", "comment", "protect", "ocr", "extras")
            self.ribbon.set_tab(next(t for t in tabs if tool in TAB_TOOLS[t]))
        for view in self.views():
            view.canvas.set_tool(tool)
            view.style_bar.refresh()
        self._sync()

    def _pick_tool(self, tool: str) -> None:
        self._organize(False)
        if tool == "ocr_area" and (view := self.current_view()):
            view.set_reviewing(False)  # back to the page, to choose the next part
        self._set_tool(tool)

    def _base_tool(self) -> None:
        """A placing tool has done its work: back to what the tab is about."""
        self._set_tool("edit" if self.ribbon.tab == "edit" else "select")

    def _ribbon_changed(self, tab: str) -> None:
        for view in self.views():
            view.style_bar.set_tab(tab)
            if tab != "start":
                view.canvas.set_blank_mode(False)
        if self._tool not in TAB_TOOLS[tab]:
            self._set_tool("edit" if tab == "edit" else "select")
        if view := self.current_view():
            view.set_organizing(tab == "pages")
            view.set_reviewing(tab == "ocr" and view.recognition.active)
            if tab == "edit" and view.scanned:
                self.message.show_message(
                    "info",
                    self.tr("Das ist ein Scan. Um seinen Text zu ändern, wird er zuerst erkannt."),
                    (self.tr("Text erkennen"), lambda: self._recognise(view, view.model.pages)),
                )
            (view.grid if tab == "pages" else view.canvas).setFocus()
        self._sync()

    def _organize(self, on: bool) -> None:
        if on != (self.ribbon.tab == "pages"):
            self.ribbon.set_tab("pages" if on else "start")
        self._sync()

    def _set_sidebar(self, on: bool) -> None:
        if not self._sidebar_for_pair:
            self._settings["sidebar"] = on
        for view in self.views():
            view.set_sidebar(on)

    def _set_continuous(self, on: bool) -> None:
        self._settings["continuous"] = on
        for view in self.views():
            view.canvas.set_continuous(on)

    def _set_fullscreen(self, on: bool) -> None:
        self.ribbon.setVisible(not on)
        if on:
            self._was_maximised = self.isMaximized()
            self.showFullScreen()
        elif self._was_maximised:
            self.showMaximized()
        else:
            self.showNormal()
        if not on:
            self.actions_["present"].setChecked(False)
        for view in self.views():
            view.set_sidebar(not on and self.actions_["sidebar"].isChecked())
        self._sync()

    _was_maximised = False

    def _present(self, on: bool) -> None:
        """Full screen, one page at a time, nothing else."""
        view = self.current_view()
        if view is None:
            return
        if on:
            self._organize(False)
            view.set_reviewing(False)
            self._pick_tool("select")
            self.message.hide()
            view.search.close_search()
            self.actions_["fullscreen"].setChecked(True)
        bars = Qt.ScrollBarPolicy
        for v in self.views():
            mine = on and v is view
            was, v.canvas.presenting = v.canvas.presenting, mine
            if mine or was:
                v.canvas.setVerticalScrollBarPolicy(
                    bars.ScrollBarAlwaysOff if mine else bars.ScrollBarAsNeeded
                )
                v.canvas.set_spread("" if mine else self._settings["spread"])
                v.canvas.set_continuous(not mine and self.actions_["continuous"].isChecked())
                v.canvas.set_fit("page" if mine else "width")
        if not on:
            self.actions_["fullscreen"].setChecked(False)
        view.canvas.setFocus()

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
        pinned = self._settings["pinned"]
        self.empty.set_recent(
            [Recent(p, self._settings.opened(p), str(p) in pinned) for p in recent]
        )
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

    def _forget(self, path: Path) -> None:
        self._settings.pin(path, False)
        self._settings.remove_recent(path)
        self._refresh_recent()

    def _pin(self, path: Path, on: bool) -> None:
        self._settings.pin(path, on)
        self._refresh_recent()

    def _clear_recent(self) -> None:
        self._settings["recent"] = []
        self._settings["places"] = {}
        self._settings["session"] = []
        self._refresh_session()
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
        self.ribbon.set_document_open(view is not None)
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
        here = min(pages[0] if organizing and pages else view.page, count - 1)
        self.status.set_page(here, count)
        self.status.set_zoom(view.review.canvas.zoom if view.reviewing else c.zoom)
        self.status.set_zoom_enabled(not organizing)
        saved = self.tr("Nicht gespeichert") if state["dirty"] else self.tr("Gespeichert")
        self.status.set_state(view.busy or saved)
        if len(pages) > 1:
            self.status.set_info(self.tr("{0} von {1} Seiten gewählt").format(len(pages), count))
        elif self._tool == "measure":
            self.status.set_info(c.measure.summary())
        else:
            self.status.set_size(*c.page_size(here))
        ready = not view.busy
        a["organize"].setChecked(organizing)
        back, forward = view.ways
        a["back"].setEnabled(back and not organizing)
        a["forward"].setEnabled(forward and not organizing)
        self.status.set_history(back, forward)
        a["save"].setEnabled(ready and (state["dirty"] or view.typing))
        a["save_as"].setEnabled(ready)
        for name, label in (("undo", state["undo"]), ("redo", state["redo"])):
            a[name].setEnabled(ready and bool(label))
            a.set_hint(name, label)
        editable = ready and not state["blocked"]
        for name in _PAGE_ACTIONS:
            a[name].setEnabled(editable)
        for name in ("rotate_left", "rotate_right", "turn", "duplicate"):
            a[name].setEnabled(editable and bool(pages))
        a["pages_earlier"].setEnabled(editable and bool(pages) and pages[0] > 0)
        a["pages_later"].setEnabled(editable and bool(pages) and pages[-1] < count - 1)
        a["delete_pages"].setEnabled(editable and 0 < len(pages) < count)
        a["copy_pages"].setEnabled(bool(pages))
        a["paste_pages"].setEnabled(editable and self._clipboard_pages() is not None)
        layer = view.layer
        kinds = layer.selected_kinds()
        objects = bool(kinds - {"annot"})
        a["copy"].setEnabled(
            (c.has_selection() or objects or layer.area is not None) and not organizing
        )
        a["paste"].setEnabled(editable)
        for name in (
            "edit_tool",
            "add_text",
            "add_image",
            "sign",
            "tick",
            *SHAPES,
            "ink",
            "note",
            "stamp",
            "form_fields",
        ):
            a[name].setEnabled(editable or (view.busy != "" and not state["blocked"]))
        for name in ("highlight", "underline", "strikeout"):
            a[name].setEnabled(editable and not organizing)
        a["fill"].setEnabled(
            ready and not state["unfillable"] and (state["form"] or not state["blocked"])
        )
        a["bookmark"].setEnabled(editable and not organizing)
        a["flatten"].setEnabled(editable and state["form"])
        a["make_form"].setEnabled(editable)
        a["signatures"].setEnabled(ready and state["signed"])
        a["seal"].setEnabled(
            ready and self.protection.waiting
        )  # only after «Digital unterschreiben»
        for name in ("redact", "redact_find", "redact_apply"):
            a[name].setEnabled(editable)
        a["read_aloud"].setChecked(self.speech.active)
        a["close_others"].setEnabled(len(self.views()) > 1)
        a["side_by_side"].setEnabled(len(self.views()) > 1 or self._pair is not None)
        for name in (
            "rename",
            "reveal",
            "copy_path",
            "protect",
            "share_check",
            "accessibility",
            "properties",
            "shrink",
            "pdfa",
            "rebuild",
            "compare",
            "table",
            "codes",
            "bills",
            "e_invoice",
            "signing",
            "sign_digital",
        ):
            a[name].setEnabled(ready)
        a["unprotect"].setEnabled(ready and state["encrypted"])
        a["delete_object"].setEnabled(bool(kinds) and editable)
        a["object_panel"].setEnabled(not organizing)
        a["object_panel"].setChecked(not view.panel.isHidden())
        view.panel.setEnabled(editable)
        for name in ("to_front", "to_back"):
            a[name].setEnabled(objects and "picture" not in kinds and editable)
        a["crop_image"].setEnabled(a["delete_object"].isEnabled())
        a["crop_image"].setChecked(layer.cropping)
        a["clean_scan"].setEnabled(editable)
        a["ocr_area"].setEnabled(editable)
        for name in ("ocr_all", "ocr_page"):
            a[name].setEnabled(editable and not view.recognition.running)
        a["print"].setEnabled(ready and state["printable"])
        for name in ("export", "split"):
            a[name].setEnabled(ready)
        a["image_replace"].setEnabled(
            editable and len(layer.selection) == 1 and bool(kinds & {"image", "picture"})
        )
        for name in ("zoom_in", "zoom_out", "zoom_100", "fit_page", "fit_width"):  # fmt: skip
            a[name].setEnabled(not organizing)
        for name in ("first", "prev"):
            a[name].setEnabled(here > 0)
        for name in ("next", "last"):
            a[name].setEnabled(here < count - 1)

    # ------------------------------------------------------------ events
    @staticmethod
    def _dropped(event) -> list[Path]:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        known = {".pdf"} | IMAGE_SUFFIXES
        return [p for p in paths if p.suffix.lower() in known]

    def dragEnterEvent(self, event) -> None:
        if self._dropped(event):
            event.acceptProposedAction()
            self.empty.set_drop_active(True)

    def dragLeaveEvent(self, _event) -> None:
        self.empty.set_drop_active(False)

    def dropEvent(self, event) -> None:
        self.empty.set_drop_active(False)
        files = self._dropped(event)
        images = [f for f in files if f.suffix.lower() in IMAGE_SUFFIXES]
        for path in files:
            if path not in images:
                self.open_path(path)
        if images:
            QTimer.singleShot(0, lambda: self.images_to_pdf(images))
