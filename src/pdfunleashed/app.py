"""Application bootstrap."""

from __future__ import annotations

import contextlib
import ctypes
import multiprocessing
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QObject, QTimer, QTranslator, Signal
from PySide6.QtWidgets import QApplication

from pdfunleashed.infrastructure import processes, setup, single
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


class _Bell(QObject):
    rung = Signal(list)  # files another start of the program was asked to open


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


def install(argv: list[str]) -> int:
    """What the setup program calls, from where it unpacked the files. Without a window."""
    root, places = setup.portable_root(), None
    if root is None:
        return 2
    if "--sandbox" in argv:  # the build tries it out without touching the user's own Windows
        base = Path(argv[argv.index("--sandbox") + 1])
        places = setup.Places(
            base / setup.NAME, base / "Menu", base / "Desktop", r"Software\PDFUnleashedSandbox"
        )
    try:
        return _install(root, places, argv)
    finally:
        if "--restart" in argv:  # the new version, or the old one if that was not possible
            target = (places or setup.Places()).target
            files = argv[argv.index("--restart") + 1 :]
            with contextlib.suppress(OSError):
                subprocess.Popen([target / setup.STARTER, *setup.MODULE, *files], cwd=target)


def _install(root: Path, places: setup.Places | None, argv: list[str]) -> int:
    if "--wait" in argv:  # for the program that is being updated, with its helpers
        processes.ended(int(argv[argv.index("--wait") + 1]), 60_000)
        until = time.monotonic() + 20
        while setup.others(places) and time.monotonic() < until:
            time.sleep(0.2)
    if "--close" in argv and not processes.close(setup.others(places)):
        return 3
    try:
        setup.install(root, places, desktop="--desktop" in argv)
    except PermissionError:
        return 3  # it is running
    except OSError:
        return 4
    return 0


def main() -> int:
    multiprocessing.freeze_support()  # must run before anything else in the frozen worker
    if "--smoke-test" in sys.argv:
        from pdfunleashed.smoke import run

        return run(Path(sys.argv[sys.argv.index("--smoke-test") + 1]))
    if "--install" in sys.argv:
        return install(sys.argv)
    # Its own taskbar identity; the portable build runs under Python's otherwise.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(setup.APP_ID)
    if "--uninstall" in sys.argv:
        from pdfunleashed.ui.setup_dialogs import uninstall

        return uninstall()
    files = [Path(a) for a in sys.argv[1:] if a.lower().endswith(".pdf")]
    door, bell = single.address(data_folder()), _Bell()
    doorbell = None
    try:
        if single.hand_over(door, files):
            return 0
    except single.OtherCopy as other:
        from pdfunleashed.ui.setup_dialogs import replace_running

        if not replace_running(other.pid):
            single.hand_over(door, files, any_copy=True)
            return 0
    with contextlib.suppress(OSError):  # without it every start simply has its own window
        doorbell = single.Doorbell(door, bell.rung.emit)
    app, window = create(sys.argv, data_folder())
    bell.rung.connect(window.receive)
    window.show()
    for path in files:
        window.open_path(path)
    QTimer.singleShot(0, lambda: window.recover(window.store.orphans()))
    ending: list[bool] = []  # Windows is shutting down, not a time to begin something
    app.commitDataRequest.connect(lambda _manager: ending.append(True))
    window.start_updates(data_folder())
    window.offer_setup()
    try:
        code = app.exec()
        if not ending:
            window.finish_updates()
        return code
    finally:
        if doorbell:
            doorbell.close()
        # Whatever still hangs: a closed program must not stay behind and answer later starts.
        hung = threading.Timer(10, os._exit, (0,))
        hung.daemon = True
        hung.start()


if __name__ == "__main__":
    raise SystemExit(main())
