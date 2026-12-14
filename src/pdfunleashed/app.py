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
from typing import TYPE_CHECKING

from pdfunleashed.infrastructure import processes, setup, single

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

    from pdfunleashed.ui.main_window import MainWindow
    from pdfunleashed.ui.theme import ThemeMode

# The PDF worker and text recognition run this module again when they start (multiprocessing
# «spawn»). Qt and the window are therefore imported only where they are used.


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
    from PySide6.QtCore import QLibraryInfo, QLocale
    from PySide6.QtWidgets import QApplication

    from pdfunleashed.infrastructure.storage.sessions import SessionStore
    from pdfunleashed.infrastructure.storage.settings import Settings
    from pdfunleashed.infrastructure.worker.client import WorkerClient
    from pdfunleashed.ui import i18n
    from pdfunleashed.ui.boot import Translator
    from pdfunleashed.ui.main_window import APP_NAME, MainWindow
    from pdfunleashed.ui.theme import ThemeManager, ThemeMode

    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    settings = Settings(data / "settings.json")
    language = i18n.choose(settings["language"] or setup.policy().get("language", ""))
    QLocale.setDefault(QLocale(f"{language}_CH"))
    translator = Translator(app, i18n.catalogue(language), i18n.recording())
    # Qt's own dialogs; there is no file for English, its original language.
    translator.load(
        f"qtbase_{language}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    )
    app.installTranslator(translator)
    app.setProperty("language", language)
    if mode is None:
        known = {m.value: m for m in ThemeMode}
        mode = known.get(settings["theme"], ThemeMode.SYSTEM)
    store = SessionStore(data / "sessions")
    return app, MainWindow(WorkerClient(), ThemeManager(app, mode), store, settings)


# Exit codes of the installation, as setup programs usually have them (MSI and others).
DONE, BAD_OPTION, RUNNING, NO_ADMIN, FAILED = 0, 87, 32, 740, 1603
MODEL_NAMES = ("meaning", "personal", "assistant")


def _options(argv: list[str]):
    import argparse

    parser = argparse.ArgumentParser(prog="pdfunleashed", add_help=False, exit_on_error=False)
    for flag in ("--install", "--allusers", "--desktop", "--no-menu", "--no-assoc", "--no-updates",
                 "--no-ai", "--close", "--quiet"):  # fmt: skip
        parser.add_argument(flag, action="store_true")
    for name in ("--target", "--language", "--models", "--model-source", "--log", "--sandbox",
                 "--same-as", "--wait"):  # fmt: skip
        parser.add_argument(name)
    parser.add_argument("--restart", nargs="*")
    return parser.parse_args(argv[1:])


def install(argv: list[str]) -> int:
    """What the setup program calls, from where it unpacked the files. Without a window.

    The options are those of ``PDF-Unleashed-Setup.exe`` (docs/installation.md), spelled for
    Python: ``--target``, ``--allusers``, ``--desktop``, ``--no-menu``, ``--no-assoc``,
    ``--no-updates``, ``--no-ai``, ``--language``, ``--models``, ``--model-source``, ``--log``.
    An update passes ``--same-as`` the folder it replaces, and takes over how it was installed.
    """
    root = setup.portable_root()
    if root is None:
        return 2
    try:
        options = _options(argv)
    except Exception:  # argparse.ArgumentError and the like: an option it does not know
        return BAD_OPTION
    log = _Log(options.log)
    log(f"PDF Unleashed {setup.version(root)}: {' '.join(argv[1:])}")
    places = None
    if options.same_as:  # an update: same folder, same choices
        before = Path(options.same_as)
        places = setup.places_of(before)
        found = setup.record(before)
        options.desktop = found.get("desktop", options.desktop)
        options.no_menu = not found.get("menu", True)
        options.no_assoc = not found.get("assoc", True)
    elif options.sandbox:  # the build tries it out without touching the user's own Windows
        base = Path(options.sandbox)
        places = setup.Places(
            base / setup.NAME, base / "Menu", base / "Desktop", r"Software\PDFUnleashedSandbox"
        )
        if options.target:
            places.target = Path(options.target)
    elif options.allusers:
        if not setup.is_admin():
            log("Für alle Benutzer braucht es Administratorrechte.")
            return NO_ADMIN
        places = setup.Places.machine(Path(options.target) if options.target else None)
    elif options.target:
        places = setup.Places(target=Path(options.target))
    target = (places or setup.Places()).target
    try:
        code = _install(root, places, options, log)
        if code == DONE:
            code = _after(target, options, log)
        log(f"Ende, Code {code}")
        return code
    finally:
        if options.restart is not None:  # the new version, or the old one if that was not possible
            with contextlib.suppress(OSError):
                subprocess.Popen([target / setup.STARTER, *setup.MODULE, *options.restart],
                                 cwd=target)  # fmt: skip


class _Log:
    """Lines for ``--log``, appended, with the time; nothing without the option."""

    def __init__(self, path: str | None):
        self.path = Path(path) if path else None

    def __call__(self, text: str) -> None:
        if self.path:
            with contextlib.suppress(OSError), self.path.open("a", encoding="utf-8") as out:
                out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")


def _install(root: Path, places, options, log) -> int:
    if options.wait:  # for the program that is being updated, with its helpers
        processes.ended(int(options.wait), 60_000)
        until = time.monotonic() + 20
        while setup.others(places) and time.monotonic() < until:
            time.sleep(0.2)
    if options.close and not processes.close(setup.others(places)):
        log("PDF Unleashed läuft noch und liess sich nicht schliessen.")
        return RUNNING
    try:
        folder = setup.install(root, places, desktop=options.desktop, menu=not options.no_menu,
                               assoc=not options.no_assoc)  # fmt: skip
    except setup.NotOurs:
        log("Der Ordner enthält schon andere Dateien. Bitte einen leeren oder neuen wählen.")
        return BAD_OPTION
    except PermissionError:
        log("PDF Unleashed läuft noch. Mit /closeapps wird es geschlossen.")
        return RUNNING
    except OSError as error:
        log(f"Installation nicht möglich: {error}")
        return FAILED
    log(f"Installiert in {folder}")
    return DONE


def _after(target: Path, options, log) -> int:
    """The administrator's rules, and AI models loaded ahead."""
    import json

    rules = {}
    if options.no_updates:
        rules["updates"] = False
    if options.no_ai:
        rules["ai"] = False
    if options.language:
        if options.language not in ("de", "fr", "it", "en"):
            log(f"Unbekannte Sprache: {options.language}")
            return BAD_OPTION
        rules["language"] = options.language
    if rules:
        (target / setup.POLICY).write_text(json.dumps(rules), "utf-8")
        log(f"Vorgaben: {rules}")
    if not options.models:
        return DONE
    from pdfunleashed.infrastructure.ai import models

    names = MODEL_NAMES if options.models == "all" else options.models.split(",")
    if unknown := [n for n in names if n not in MODEL_NAMES]:
        log(f"Unbekannte KI-Modelle: {', '.join(unknown)}")
        return BAD_OPTION
    wanted = set(names)
    for name in names:  # those a model works with come along
        wanted.update(models.MANIFEST[name].get("needs", ()))
    for name in [n for n in MODEL_NAMES if n in wanted]:
        model = models.Model(name, target / "models" / name)
        if model.installed:
            log(f"KI-Modell {name}: schon da")
            continue
        try:
            fetch = (
                models.local(Path(options.model_source), model) if options.model_source else None
            )
            models.install(model, **({"fetch": fetch} if fetch else {}))
        except (OSError, models.Stopped) as error:
            log(f"KI-Modell {name}: nicht geladen ({error})")
            return FAILED
        log(f"KI-Modell {name}: geladen und geprüft")
    return DONE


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

        return uninstall(quiet="--quiet" in sys.argv)
    from PySide6.QtCore import QTimer

    from pdfunleashed.ui.boot import Bell

    files = [Path(a) for a in sys.argv[1:] if a.lower().endswith(".pdf")]
    door, bell = single.address(data_folder()), Bell()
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
        doorbell = single.Doorbell(door, bell.ring)
    app, window = create(sys.argv, data_folder())
    bell.answer(window.receive)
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
