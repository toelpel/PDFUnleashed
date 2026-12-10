"""Application bootstrap."""

from __future__ import annotations

import contextlib
import ctypes
import multiprocessing
import os
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTimer, QTranslator
from PySide6.QtWidgets import QApplication

from pdfunleashed.infrastructure.setup import APP_ID
from pdfunleashed.infrastructure.storage.sessions import SessionStore
from pdfunleashed.infrastructure.storage.settings import Settings
from pdfunleashed.infrastructure.worker.client import WorkerClient
from pdfunleashed.ui.main_window import APP_NAME, MainWindow
from pdfunleashed.ui.theme import ThemeManager, ThemeMode


class _Translator(QTranslator):
    """Keys are called what is printed on Swiss keyboards: «Ctrl», not «Strg»."""

    def translate(self, context, text, disambiguation=None, n=-1):
        if context == "QShortcut" and text in ("Ctrl", "Shift"):
            return text
        # An empty text would count as a translation.
        return super().translate(context, text, disambiguation, n) or None


def data_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    folder, former = Path(base) / "PDFUnleashed", Path(base) / "PDFStudio"
    if former.is_dir() and not folder.exists():  # the program's working title
        with contextlib.suppress(OSError):
            former.rename(folder)
    return folder


def create(
    argv: list[str], data: Path, mode: ThemeMode | None = None
) -> tuple[QApplication, MainWindow]:
    """``data`` holds the settings and the working copies of open documents."""
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    QLocale.setDefault(QLocale("de_CH"))
    translator = _Translator(app)  # Qt's own dialogs in German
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
        from pdfunleashed.smoke import run

        return run(Path(sys.argv[sys.argv.index("--smoke-test") + 1]))
    # Its own taskbar identity; the portable build runs under Python's otherwise.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    if "--uninstall" in sys.argv:
        from pdfunleashed.ui.setup_dialogs import uninstall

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
