"""Keeping the program up to date without getting in the way.

An installed copy loads a newer version in the background and swaps it in after the program has
been closed. A portable copy only says that there is one. From source there is nothing to update.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QMenu, QToolButton, QWidget

from pdfunleashed.infrastructure import setup, update
from pdfunleashed.infrastructure.storage.settings import Settings

FIRST_MS = 10_000  # after the start, which has better things to do
AGAIN_MS = 3_600_000  # how often to see whether a day has passed
EVERY, AFTER_TROUBLE = timedelta(days=1), timedelta(hours=4)


class Updates(QObject):
    said = Signal(str, str)  # severity and text, only ever in answer to the user
    wants_restart = Signal()
    _result = Signal(object, bool)  # from the background thread

    def __init__(self, parent: QWidget, settings: Settings):
        super().__init__(parent)
        self._settings = settings
        self._data: Path | None = None
        self._busy = self._ending = False
        self.ready: tuple[str, Path] | None = None  # loaded, with its folder
        self.known = ""  # newer, but not loaded
        self.restart = False
        self._result.connect(self._done)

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
        self._data = data
        before, now = self._settings["version"], setup.version()
        self._settings["version"] = now
        if setup.runs_installed():
            self.ready = update.waiting(data, now)
        self._show()
        timer = QTimer(self, interval=AGAIN_MS)
        timer.timeout.connect(self.look)
        timer.start()
        QTimer.singleShot(FIRST_MS, self, self.look)
        return now if before and update.is_newer(now, before) else ""

    def finish(self, files: list[Path]) -> None:
        """The program has been closed: swap in the version that is waiting."""
        self._ending = True
        if self.ready and (self.restart or self._settings["updates"]):
            update.install_when_closed(
                self.ready[1], restart=self.restart, files=files if self.restart else []
            )

    # ------------------------------------------------------------ looking
    def look(self, *, asked: bool = False) -> None:
        if not self._data:
            return
        if self._busy:
            if asked:
                self.said.emit("info", self.tr("Es wird bereits nach Updates gesucht."))
            return
        if not asked and not self._is_due():
            return
        self._settings["checked"] = datetime.now().isoformat(timespec="seconds")
        self._busy = True
        if asked:
            self.said.emit("info", self.tr("Es wird nach Updates gesucht …"))
        threading.Thread(target=self._work, args=(asked,), daemon=True).start()

    def _is_due(self) -> bool:
        if not self._settings["updates"]:
            return False
        try:
            passed = datetime.now() - datetime.fromisoformat(self._settings["checked"])
        except ValueError:
            return True
        return not timedelta() <= passed < EVERY

    def _work(self, asked: bool) -> None:
        """On a thread of its own: nothing of the window is touched here."""
        try:
            try:
                release = update.latest()
                result: object = None
                if update.is_newer(release.version, self._newest()):
                    result = release.version
                    if setup.runs_installed():
                        if asked:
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

    def _done(self, result, asked: bool) -> None:
        self._busy = False
        if isinstance(result, OSError):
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
