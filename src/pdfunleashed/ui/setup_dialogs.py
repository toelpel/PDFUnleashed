"""Setting PDF Unleashed up for this user, and removing it again."""

from __future__ import annotations

import shutil
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QWidget

from pdfunleashed.infrastructure import processes, setup
from pdfunleashed.infrastructure.storage.sessions import SessionStore

from .dialogs import _choose, tr

SOURCE = "https://github.com/toelpel/PDFUnleashed"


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


def about(parent: QWidget) -> None:
    root = setup.portable_root()
    box = QMessageBox(QMessageBox.Icon.Information, tr("Über PDF Unleashed"), setup.NAME,
                      parent=parent)  # fmt: skip
    box.setTextFormat(Qt.TextFormat.PlainText)
    version = setup.build() or tr("Entwicklung")
    box.setInformativeText(
        tr("Version {0}\n\nOrdner: {1}\n\nFreie Software unter der Lizenz AGPL-3.0.\nQuelltext: {2}")
        .format(version, root or Path(__file__).resolve().parents[2], SOURCE)
    )  # fmt: skip
    box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    box.exec()


def _closing(pids: list[int]) -> bool:
    """Close other copies while the user answers what they ask about unsaved work."""
    return processes.close(pids, idle=QApplication.processEvents)


def replace_running(pid: int) -> bool:
    """Another copy runs. True once it is closed, False to go on with that one."""
    _app = QApplication.instance() or QApplication(sys.argv)
    where = processes.image(pid)
    folder = where.parent.parent if where else ""
    while processes.image(pid):
        if _choose(
            None, setup.NAME, tr("Eine andere Version von PDF Unleashed ist noch offen."),
            tr("Sie läuft aus diesem Ordner:\n{0}\n\nSoll sie geschlossen werden? Bei nicht "
               "gespeicherten Änderungen fragt sie nach.").format(folder),
            tr("Schliessen und neue öffnen"), tr("Bei der anderen bleiben"),
        ):  # fmt: skip
            return False
        if _closing([pid]):
            break
    return True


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
    if others := setup.others():
        _closing(others)
    store = SessionStore(data / "sessions")
    if setup.others() or store.others_running():
        store.close()
        QMessageBox.warning(None, setup.NAME, tr("PDF Unleashed läuft noch. Bitte schliessen Sie "
                            "es zuerst."))  # fmt: skip
        return 1
    kept = store.orphans()  # unsaved work is never removed along with the program
    store.close()
    shutil.rmtree(data / "updates", ignore_errors=True)
    if not kept:
        shutil.rmtree(data, ignore_errors=True)
    setup.unregister()
    setup.remove_folder_later()
    QMessageBox.information(None, setup.NAME, tr("PDF Unleashed wurde entfernt."))
    app.quit()
    return 0
