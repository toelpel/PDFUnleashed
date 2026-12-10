"""Application bootstrap."""

from __future__ import annotations

import ctypes
import multiprocessing
import os
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTimer, QTranslator
from PySide6.QtWidgets import QApplication

from pdfstudio.infrastructure.setup import APP_ID
from pdfstudio.infrastructure.storage.sessions import SessionStore
from pdfstudio.infrastructure.storage.settings import Settings
from pdfstudio.infrastructure.worker.client import WorkerClient
from pdfstudio.ui.main_window import APP_NAME, MainWindow
from pdfstudio.ui.theme import ThemeManager, ThemeMode


def data_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "PDFStudio"


def create(
    argv: list[str], data: Path, mode: ThemeMode | None = None
) -> tuple[QApplication, MainWindow]:
    """``data`` holds the settings and the working copies of open documents."""
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    QLocale.setDefault(QLocale("de_CH"))
    translator = QTranslator(app)  # Qt's own dialogs in German
    if translator.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    settings = Settings(data / "settings.json")
    if mode is None:
        known = {m.value: m for m in ThemeMode}
        mode = known.get(settings["theme"], ThemeMode.SYSTEM)
    store = SessionStore(data / "sessions")
    return app, MainWindow(WorkerClient(), ThemeManager(app, mode), store, settings)


def main() -> int:
    multiprocessing.freeze_support()  # must run before anything else in the frozen worker
    if "--smoke-test" in sys.argv:
        from pdfstudio.smoke import run

        return run(Path(sys.argv[sys.argv.index("--smoke-test") + 1]))
    # Its own taskbar identity; the portable build runs under Python's otherwise.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    if "--uninstall" in sys.argv:
        from pdfstudio.ui.setup_dialogs import uninstall

        return uninstall()
    app, window = create(sys.argv, data_folder())
    window.show()
    for arg in sys.argv[1:]:
        if arg.lower().endswith(".pdf"):
            window.open_path(Path(arg))
    QTimer.singleShot(0, lambda: window.recover(window.store.orphans()))
    window.offer_setup()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
