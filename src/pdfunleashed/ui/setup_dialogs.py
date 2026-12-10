"""Setting PDF Unleashed up for this user, and removing it again."""

from __future__ import annotations

import shutil
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QWidget

from pdfunleashed.infrastructure import setup
from pdfunleashed.infrastructure.storage.sessions import SessionStore

from .dialogs import _choose, tr


class Installer(QObject):
    """Copies the program in the background; the window stays responsive."""

    finished = Signal(str)  # what went wrong, empty if nothing

    def __init__(self, parent: QWidget, root: Path):
        super().__init__(parent)
        self._root = root
        self._bar = QProgressDialog(tr("PDF Unleashed wird eingerichtet …"), "", 0, 0, parent)
        self._bar.setCancelButton(None)
        self._bar.setWindowModality(Qt.WindowModality.WindowModal)
        self._bar.setWindowTitle(tr("Einrichten"))
        self.finished.connect(self._bar.close)
        self.finished.connect(self.deleteLater)

    def start(self) -> None:
        self._bar.show()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        problem = ""
        try:
            setup.install(self._root)
        except OSError:
            problem = tr("Das Einrichten war nicht möglich. Läuft PDF Unleashed noch in einem "
                         "anderen Fenster?")  # fmt: skip
        self.finished.emit(problem)


def confirm_install(parent: QWidget) -> bool:
    return not _choose(
        parent, tr("Auf diesem Computer einrichten"),
        tr("PDF Unleashed wird in Ihr Benutzerprofil kopiert und erscheint im Startmenü "
           "und unter «Öffnen mit»."),
        tr("Es braucht keine Administratorrechte. Entfernen können Sie es jederzeit "
           "in den Windows-Einstellungen unter «Apps»."),
        tr("Einrichten"), tr("Abbrechen"),
    )  # fmt: skip


def uninstall() -> int:
    """Entry point of the uninstall command in the Windows settings."""
    from pdfunleashed.app import data_folder

    app = QApplication.instance() or QApplication(sys.argv)
    answer = _choose(
        None, setup.NAME, tr("PDF Unleashed von diesem Computer entfernen?"),
        tr("Ihre PDF-Dateien und nicht gespeicherte Änderungen bleiben erhalten."),
        tr("Entfernen"), tr("Abbrechen"),
    )  # fmt: skip
    if answer:
        return 1
    data = data_folder()
    store = SessionStore(data / "sessions")
    if store.others_running():
        store.close()
        QMessageBox.warning(None, setup.NAME, tr("PDF Unleashed läuft noch. Bitte schliessen Sie "
                            "es zuerst."))  # fmt: skip
        return 1
    kept = store.orphans()  # unsaved work is never removed along with the program
    store.close()
    if not kept:
        shutil.rmtree(data, ignore_errors=True)
    setup.unregister()
    setup.remove_folder_later()
    QMessageBox.information(None, setup.NAME, tr("PDF Unleashed wurde entfernt."))
    app.quit()
    return 0
