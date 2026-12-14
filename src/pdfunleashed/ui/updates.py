"""Keeping the program up to date without getting in the way.

An installed copy loads a newer version in the background and swaps it in after the program has
been closed. A portable copy only says that there is one. From source there is nothing to update.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure import setup, update
from pdfunleashed.infrastructure.storage.settings import Settings

from . import theme
from .components import label
from .icons import icon

FIRST_MS = 10_000  # after the start, which has better things to do
AGAIN_MS = 900_000  # how often to see whether it is time to look again
EVERY = timedelta(hours=4)  # while the program stays open
AT_START = timedelta(hours=1)  # a new start looks again unless it has just looked
AFTER_TROUBLE = timedelta(hours=1)


def allowed() -> bool:
    """Whether this copy looks for updates at all: an administrator can switch that off."""
    return setup.policy().get("updates", True) is not False


class Updates(QObject):
    said = Signal(str, str)  # severity and text, only ever in answer to the user
    wants_restart = Signal()
    changed = Signal()  # ``state`` is different
    _result = Signal(object, bool)  # from the background thread
    _loading = Signal(str)  # from the background thread: this version is being loaded

    def __init__(self, parent: QWidget, settings: Settings):
        super().__init__(parent)
        self._settings = settings
        self._data: Path | None = None
        self._busy = self._ending = False
        self.ready: tuple[str, Path] | None = None  # loaded, with its folder
        self.known = ""  # newer, but not loaded
        self.restart = False
        # idle, searching, loading, latest, ready, known or failed; see ``status``
        self.state = "idle"
        self.loading = ""
        self._quiet = False
        self._result.connect(self._done)
        self._loading.connect(self._now_loading)

        self.button = QToolButton(parent)
        self.button.setProperty("role", "text")
        self.button.setObjectName("updateButton")
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._menu = QMenu(self.button)
        self.act = self._menu.addAction("")
        self.act.triggered.connect(self._act)
        self._menu.addAction(self.tr("Was ist neu?")).triggered.connect(self.show_news)
        self.button.setMenu(self._menu)
        self.button.hide()

        self.search = QAction(self.tr("Nach Updates suchen"), self)
        self.search.triggered.connect(lambda: self.look(asked=True))
        self.automatic = QAction(
            self.tr("Updates automatisch installieren") if setup.runs_installed()
            else self.tr("Automatisch nach Updates suchen"),
            self, checkable=True, checked=settings["updates"],
        )  # fmt: skip
        self.automatic.toggled.connect(self._set_automatic)

    # ------------------------------------------------------------ start and end
    def start(self, data: Path) -> str:
        """Begin to look from time to time. Returns the version this start brought, if any."""
        if not setup.portable_root():
            return ""
        before, now = self._settings["version"], setup.version()
        self._settings["version"] = now
        if not allowed():  # switched off for everybody when it was installed
            return now if before and update.is_newer(now, before) else ""
        self._data = data
        if setup.runs_installed():
            self.ready = update.waiting(data, now)
        if self.ready:
            self.state = "ready"
        self._show()
        timer = QTimer(self, interval=AGAIN_MS)
        timer.timeout.connect(self.look)
        timer.start()
        QTimer.singleShot(FIRST_MS, self, lambda: self.look(after=AT_START))
        return now if before and update.is_newer(now, before) else ""

    def finish(self, files: list[Path]) -> None:
        """The program has been closed: swap in the version that is waiting."""
        self._ending = True
        if self.ready and (self.restart or self._settings["updates"]):
            update.install_when_closed(
                self.ready[1], restart=self.restart, files=files if self.restart else []
            )

    # ------------------------------------------------------------ looking
    @property
    def available(self) -> bool:
        """Whether this copy can be updated at all; from source it cannot."""
        return self._data is not None

    def look(self, *, asked: bool = False, quiet: bool = False,
             after: timedelta = EVERY) -> None:  # fmt: skip
        """``asked``: by the user, so even when switched off; ``quiet``: answered elsewhere."""
        if not self._data:
            return
        if self._busy:
            if asked and not quiet:
                self.said.emit("info", self.tr("Es wird bereits nach Updates gesucht."))
            return
        if not asked and not self._is_due(after):
            return
        self._settings["checked"] = datetime.now().isoformat(timespec="seconds")
        self._busy, self._quiet = True, quiet
        self._set_state("searching")
        if asked and not quiet:
            self.said.emit("info", self.tr("Es wird nach Updates gesucht …"))
        threading.Thread(target=self._work, args=(asked,), daemon=True).start()

    def _is_due(self, after: timedelta = EVERY) -> bool:
        if not self._settings["updates"]:
            return False
        try:
            passed = datetime.now() - datetime.fromisoformat(self._settings["checked"])
        except ValueError:
            return True
        return not timedelta() <= passed < after

    def _work(self, asked: bool) -> None:
        """On a thread of its own: nothing of the window is touched here."""
        try:
            try:
                release = update.latest()
                result: object = None
                if update.is_newer(release.version, self._newest()):
                    result = release.version
                    if setup.runs_installed():
                        self._loading.emit(release.version)
                        if asked and not self._quiet:
                            text = self.tr("Version {0} wird im Hintergrund geladen …")
                            self.said.emit("info", text.format(release.version))
                        folder = update.stage(self._data, release, lambda: self._ending)
                        result = release.version, folder
            except OSError as error:
                result = error
            self._result.emit(result, asked)
        except update.Stopped, RuntimeError:  # the program ends
            return

    def _newest(self) -> str:
        return self.ready[0] if self.ready else setup.version()

    def _now_loading(self, version: str) -> None:
        self.loading = version
        self._set_state("loading")

    def _set_state(self, state: str) -> None:
        self.state = state
        self.changed.emit()

    def _done(self, result, asked: bool) -> None:
        self._busy = False
        asked = asked and not self._quiet
        if isinstance(result, OSError):
            self._set_state("failed")
            if asked:
                self.said.emit("warning", self.tr("Die Suche nach Updates war nicht möglich. "
                               "Besteht eine Verbindung zum Internet?"))  # fmt: skip
            again = datetime.now() - EVERY + AFTER_TROUBLE
            self._settings["checked"] = again.isoformat(timespec="seconds")
            return
        if isinstance(result, tuple):
            self.ready = result
        elif result:
            self.known = result
        self._show()
        self._set_state("ready" if self.ready else "known" if self.known else "latest")
        if not asked:
            return
        if self.ready:
            text = self.tr("Version {0} ist bereit. Sie wird installiert, sobald Sie "
                           "PDF Unleashed schliessen.").format(self.ready[0])  # fmt: skip
        elif self.known:
            text = self.tr("Version {0} ist verfügbar.").format(self.known)
        else:
            text = self.tr("Sie haben die neueste Version ({0}).").format(setup.version())
        self.said.emit("success", text)

    # ------------------------------------------------------------ what there is to see
    def _show(self) -> None:
        if self.ready:
            self.button.setText(self.tr("Update bereit"))
            tip = self.tr("Version {0} wird nach dem Schliessen von PDF Unleashed installiert")
            self.button.setToolTip(tip.format(self.ready[0]))
            self.act.setText(self.tr("Jetzt neu starten und aktualisieren"))
        elif self.known:
            self.button.setText(self.tr("Update verfügbar"))
            self.button.setToolTip(self.tr("Version {0} ist verfügbar").format(self.known))
            self.act.setText(self.tr("Herunterladen …"))
        self.button.setAccessibleName(f"{self.button.text()}. {self.button.toolTip()}")
        self.button.setVisible(bool(self.ready or self.known))

    def _act(self) -> None:
        if self.ready:
            self.restart = True
            self.wants_restart.emit()
        else:
            self.show_news()

    def show_news(self) -> None:
        version = self.ready[0] if self.ready else self.known or setup.version()
        QDesktopServices.openUrl(QUrl(update.page(version)))

    def _set_automatic(self, on: bool) -> None:
        self._settings["updates"] = on
        if on:
            self.look()


SOURCE = "https://github.com/toelpel/PDFUnleashed"


class AboutDialog(QDialog):
    """Version, licence and, like a browser does it, whether there is a newer version.

    With automatic updates on, opening it looks for one; otherwise a button does.
    """

    def __init__(self, parent: QWidget, updates: Updates):
        super().__init__(parent)
        self.updates = updates
        self.setWindowTitle(self.tr("Über PDF Unleashed"))
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        title = label(setup.NAME, "title")
        box.addWidget(title)
        version = label(self.tr("Version {0}").format(setup.build() or self.tr("Entwicklung")))
        version.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(version)

        # Like a browser: whether this is the newest version sits right under the version.
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE_M)
        self.sign = QLabel()
        self.sign.setFixedSize(24, 24)
        self.sign.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.sign, 0, Qt.AlignmentFlag.AlignTop)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setAccessibleName(self.tr("Updates"))
        row.addWidget(self.status, 1)
        self.button = QPushButton()
        self.button.setAutoDefault(False)  # focus alone must not make it the blue one
        self.button.clicked.connect(self._button)
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(row)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setProperty("role", "rule")
        box.addWidget(line)
        root = setup.portable_root() or Path(__file__).resolve().parents[2]
        facts = QLabel(
            self.tr("Freie Software unter der Lizenz AGPL-3.0.\nQuelltext: {0}").format(SOURCE)
        )
        facts.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        facts.setWordWrap(True)
        box.addWidget(facts)
        folder = label(self.tr("Ordner: {0}").format(root), "secondary")
        folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        folder.setWordWrap(True)
        box.addWidget(folder)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.close_button = buttons.button(QDialogButtonBox.StandardButton.Close)
        self.close_button.setText(self.tr("Schliessen"))
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.setMinimumWidth(480)

        updates.changed.connect(self._show)
        if updates.available and updates.automatic.isChecked() and updates.state in (
            "idle", "latest", "failed",
        ):  # fmt: skip
            updates.look(asked=True, quiet=True)
        self._show()

    def _show(self) -> None:
        u = self.updates
        button, sign, role = "", "refresh-cw", "text_secondary"
        if not u.available:
            sign = "info"
            text = self.tr("Diese Fassung läuft aus dem Quelltext; Updates gibt es nur für die "
                           "heruntergeladene.")  # fmt: skip
        elif u.state == "searching":
            text = self.tr("Es wird nach Updates gesucht …")
        elif u.state == "loading":
            text = self.tr("Version {0} wird geladen …").format(u.loading)
        elif u.ready:
            text = self.tr("Version {0} ist bereit und wird beim Schliessen installiert.").format(
                u.ready[0]
            )
            button, sign, role = self.tr("Jetzt neu starten"), "download", "accent"
        elif u.known:
            text = self.tr("Version {0} ist verfügbar.").format(u.known)
            button, sign, role = self.tr("Herunterladen …"), "download", "accent"
        elif u.state == "latest":
            text = self.tr("PDF Unleashed ist auf dem neuesten Stand.")
            button, sign, role = self.tr("Erneut suchen"), "check", "success"
        elif u.state == "failed":
            sign, role = "triangle-alert", "warning"
            text = self.tr("Die Suche nach Updates war nicht möglich. Besteht eine Verbindung "
                           "zum Internet?")  # fmt: skip
            button = self.tr("Erneut suchen")
        else:
            text = self.tr("Automatische Updates sind ausgeschaltet.")
            button, sign = self.tr("Nach Updates suchen"), "info"
        self.status.setText(text)
        dpr = self.devicePixelRatioF()
        picture = icon(sign, role).pixmap(round(20 * dpr), round(20 * dpr))
        picture.setDevicePixelRatio(dpr)  # sharp on a high-resolution screen
        self.sign.setPixmap(picture)
        self.button.setText(button)
        self.button.setVisible(bool(button))
        # A waiting update is the one thing to do here, so it gets the blue button.
        self.button.setDefault(role == "accent")
        self.close_button.setDefault(role != "accent")

    def _button(self) -> None:
        u = self.updates
        if u.ready:
            self.accept()
            u.act.trigger()
        elif u.known:
            u.show_news()
        else:
            u.look(asked=True, quiet=True)
