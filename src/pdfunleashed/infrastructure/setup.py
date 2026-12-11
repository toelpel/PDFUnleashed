"""Setting PDF Unleashed up for the current user, from inside the portable folder.

``PDF-Unleashed-Setup.exe`` only unpacks that folder and starts ``install`` from it (ADR-0008).
Everything lands in the user's own profile and registry hive, so no administrator is needed.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import shutil
import subprocess
import sys
import uuid
import winreg
from ctypes import wintypes
from dataclasses import dataclass, field
from pathlib import Path

from . import processes

APP_ID = "PDFUnleashed.App"
PROG_ID = "PDFUnleashed.Document"
NAME = "PDF Unleashed"
MODULE = ("-m", "pdfunleashed.app")
STARTER = Path("runtime") / "pythonw.exe"


def _desktop() -> Path:
    """Asked of Windows, because OneDrive may have moved it."""
    out = ctypes.c_wchar_p()
    folder = _GUID.of("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")
    ctypes.oledll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(out))
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def _profile(name: str, *rest: str) -> Path:
    return Path(os.environ[name]).joinpath(*rest)


@dataclass
class Places:
    """Where things go; tests use others."""

    target: Path = field(default_factory=lambda: _profile("LOCALAPPDATA", "Programs", NAME))
    menu: Path = field(
        default_factory=lambda: _profile(
            "APPDATA", "Microsoft", "Windows", "Start Menu", "Programs"
        )
    )
    desktop: Path = field(default_factory=lambda: _desktop())
    registry: str = "Software"  # below HKEY_CURRENT_USER

    @property
    def shortcut(self) -> Path:
        return self.menu / f"{NAME}.lnk"

    @property
    def desktop_shortcut(self) -> Path:
        return self.desktop / f"{NAME}.lnk"

    @property
    def capabilities(self) -> str:
        return rf"{self.registry}\PDFUnleashed\Capabilities"

    @property
    def classes(self) -> str:
        return rf"{self.registry}\Classes"

    @property
    def uninstall(self) -> str:
        return rf"{self.registry}\Microsoft\Windows\CurrentVersion\Uninstall\PDFUnleashed"


def portable_root() -> Path | None:
    """The folder of the packaged program, None when running from source."""
    root = Path(sys.executable).resolve().parent.parent
    ours = (root / STARTER).is_file() and (root / "app" / "pdfunleashed").is_dir()
    return root if ours else None


def is_installed(places: Places | None = None) -> bool:
    return ((places or Places()).target / STARTER).is_file()


def runs_installed(places: Places | None = None) -> bool:
    root = portable_root()
    return root is not None and root == (places or Places()).target.resolve()


def _stamp(root: Path | None) -> list[str]:
    """What the build wrote down: the version, and when it was built."""
    try:
        text = (root / "build.txt").read_text("utf-8") if root else ""
    except OSError, ValueError:
        return []
    return [line.strip() for line in text.splitlines() if line.strip()]


def version(root: Path | None = None) -> str:
    """Of this program, or of the one in ``root``. Empty when running from source."""
    return next(iter(_stamp(root or portable_root())), "")


def build() -> str:
    """Version and time, as shown to the user. Empty when running from source."""
    lines = _stamp(portable_root())
    return f"{lines[0]} ({lines[1]})" if len(lines) > 1 else "".join(lines)


def others(places: Places | None = None) -> list[int]:
    """Processes running from the installed folder, other than this one."""
    return processes.running_in((places or Places()).target)


# ------------------------------------------------------------------ install
def install(root: Path, places: Places | None = None, *, desktop: bool = False) -> Path:
    """Copy the program into the profile and register it. Returns its folder.

    Raises OSError with the old installation untouched, e.g. because it is running.
    """
    places = places or Places()
    target = places.target
    if root.resolve() != target.resolve():
        # Windows lets the folder of a running program be renamed. The old one would go on
        # running and answer every start of the new one.
        if others(places):
            raise PermissionError(f"{NAME} is running")
        target.parent.mkdir(parents=True, exist_ok=True)
        for left in target.parent.glob(f"{target.name}.*-??????"):  # of earlier updates
            shutil.rmtree(left, ignore_errors=True)
        fresh = target.with_name(f"{target.name}.new-{uuid.uuid4().hex[:6]}")
        old = target.with_name(f"{target.name}.old-{uuid.uuid4().hex[:6]}")
        try:
            shutil.copytree(root, fresh)
            if others(places):  # started in the meantime
                raise PermissionError(f"{NAME} is running")
            if target.exists():
                os.replace(target, old)  # fails as a whole while the program is running
            try:
                os.replace(fresh, target)
            except OSError:
                if old.exists():
                    os.replace(old, target)
                raise
        finally:
            shutil.rmtree(fresh, ignore_errors=True)
            shutil.rmtree(old, ignore_errors=True)
    _register(places, desktop=desktop)
    return target


def _register(places: Places, *, desktop: bool = False) -> None:
    starter = places.target / STARTER
    icon = places.target / f"{NAME}.ico"
    for link in (places.shortcut, *([places.desktop_shortcut] if desktop else [])):
        link.parent.mkdir(parents=True, exist_ok=True)
        create_shortcut(
            link, starter, subprocess.list2cmdline(MODULE), places.target,
            icon if icon.is_file() else starter,
        )  # fmt: skip
    command = f'"{starter}" {" ".join(MODULE)}'
    _set(rf"{places.classes}\{PROG_ID}", "", "PDF-Dokument")
    _set(rf"{places.classes}\{PROG_ID}", "FriendlyTypeName", "PDF-Dokument")
    _set(rf"{places.classes}\{PROG_ID}\Application", "ApplicationName", NAME)
    _set(rf"{places.classes}\{PROG_ID}\Application", "ApplicationIcon", str(icon))
    _set(rf"{places.classes}\{PROG_ID}\Application", "AppUserModelID", APP_ID)
    _set(rf"{places.classes}\{PROG_ID}\DefaultIcon", "", str(icon))
    _set(rf"{places.classes}\{PROG_ID}\shell\open\command", "", f'{command} "%1"')
    # Only an entry under "Öffnen mit": the default program stays the user's choice.
    _set(rf"{places.classes}\.pdf\OpenWithProgids", PROG_ID, "")
    # Makes it one of the programs to choose from under "Standard-Apps" in the Windows settings.
    _set(places.capabilities, "ApplicationName", NAME)
    _set(places.capabilities, "ApplicationDescription", "PDFs lesen, bearbeiten und ordnen")
    _set(places.capabilities, "ApplicationIcon", str(icon))
    _set(rf"{places.capabilities}\FileAssociations", ".pdf", PROG_ID)
    _set(rf"{places.registry}\RegisteredApplications", NAME, places.capabilities)
    for name, value in (
        ("DisplayName", NAME), ("DisplayIcon", str(icon)), ("Publisher", NAME),
        ("InstallLocation", str(places.target)), ("UninstallString", f"{command} --uninstall"),
    ):  # fmt: skip
        _set(places.uninstall, name, value)
    if number := version(places.target):
        _set(places.uninstall, "DisplayVersion", number)
    for name in ("NoModify", "NoRepair"):
        _set(places.uninstall, name, 1)
    _notify_shell()


def _set(key: str, name: str, value: str | int) -> None:
    kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, access=winreg.KEY_WRITE) as handle:
        winreg.SetValueEx(handle, name, 0, kind, value)


# ------------------------------------------------------------------ default program
DEFAULTS_PAGE = "ms-settings:defaultapps?registeredAppUser=PDF%20Unleashed"


def is_default() -> bool:
    """Whether a double click on a PDF opens this program. Windows lets only the user decide."""
    ole = ctypes.oledll.ole32
    pointer, name = ctypes.c_void_p(), ctypes.c_wchar_p()
    try:
        with contextlib.suppress(OSError):
            ole.CoInitialize(None)
        ole.CoCreateInstance(
            ctypes.byref(_GUID.of("591209C7-767B-42B2-9FBA-44EE4615F2C7")), None, 1,
            ctypes.byref(_GUID.of("4E530B0A-E611-4C77-A3AC-9031D022281B")), ctypes.byref(pointer),
        )  # fmt: skip
        _call(pointer, 3, (ctypes.c_wchar_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p),
              ".pdf", 0, 1, ctypes.byref(name))  # fmt: skip
        return name.value == PROG_ID
    except OSError:
        return False
    finally:
        ctypes.windll.ole32.CoTaskMemFree(name)
        if pointer:
            table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(pointer)


# ------------------------------------------------------------------ uninstall
def unregister(places: Places | None = None) -> None:
    places = places or Places()
    places.shortcut.unlink(missing_ok=True)
    places.desktop_shortcut.unlink(missing_ok=True)
    _delete_tree(rf"{places.registry}\PDFUnleashed")
    with (
        contextlib.suppress(OSError),
        winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"{places.registry}\RegisteredApplications", 0,
            winreg.KEY_WRITE,
        ) as key,
    ):  # fmt: skip
        winreg.DeleteValue(key, NAME)
    _delete_tree(rf"{places.classes}\{PROG_ID}")
    _delete_tree(places.uninstall)
    with (
        contextlib.suppress(OSError),
        winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"{places.classes}\.pdf\OpenWithProgids", 0,
            winreg.KEY_WRITE,
        ) as key,
    ):  # fmt: skip
        winreg.DeleteValue(key, PROG_ID)
    _notify_shell()


def _delete_tree(key: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            children = [winreg.EnumKey(handle, i) for i in range(winreg.QueryInfoKey(handle)[0])]
    except OSError:
        return
    for child in children:
        _delete_tree(rf"{key}\{child}")
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)


def remove_folder_later(places: Places | None = None) -> None:
    """Delete the program folder once this process, which runs from it, has ended."""
    target = (places or Places()).target.resolve()
    if target.name != NAME or not (target / STARTER).is_file() or '"' in str(target):
        return
    system = Path(os.environ["SYSTEMROOT"]) / "System32"
    subprocess.Popen(
        f'"{system / "cmd.exe"}" /d /c "{system / "PING.EXE"}" -n 4 127.0.0.1 >nul '
        f'& rd /s /q "{target}"',
        cwd=system,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


# ------------------------------------------------------------------ Windows shell
class _GUID(ctypes.Structure):
    _fields_ = (
        ("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD),
        ("d", ctypes.c_ubyte * 8),
    )  # fmt: skip

    @classmethod
    def of(cls, text: str) -> _GUID:
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PropertyKey(ctypes.Structure):
    _fields_ = (("id", _GUID), ("number", wintypes.DWORD))


class _PropVariant(ctypes.Structure):
    _fields_ = (
        ("vt", ctypes.c_ushort), ("r", ctypes.c_ushort * 3),
        ("text", ctypes.c_wchar_p), ("pad", ctypes.c_void_p),
    )  # fmt: skip


def _call(pointer: ctypes.c_void_p, index: int, types: tuple, *args) -> None:
    """Call a COM method by its place in the interface; raises OSError on failure."""
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[index])(pointer, *args)


def create_shortcut(path: Path, program: Path, arguments: str, folder: Path, icon: Path) -> None:
    ole = ctypes.oledll.ole32
    with contextlib.suppress(OSError):  # already initialised by Qt
        ole.CoInitialize(None)
    opened: list[ctypes.c_void_p] = []

    def ask(pointer: ctypes.c_void_p, interface: str) -> ctypes.c_void_p:
        out = ctypes.c_void_p()
        guid = _GUID.of(interface)
        _call(pointer, 0, (ctypes.c_void_p, ctypes.c_void_p),
              ctypes.byref(guid), ctypes.byref(out))  # fmt: skip
        opened.append(out)
        return out

    link = ctypes.c_void_p()
    ole.CoCreateInstance(
        ctypes.byref(_GUID.of("00021401-0000-0000-C000-000000000046")), None, 1,
        ctypes.byref(_GUID.of("000214F9-0000-0000-C000-000000000046")), ctypes.byref(link),
    )  # fmt: skip
    opened.append(link)
    try:
        text = (ctypes.c_wchar_p,)
        _call(link, 20, text, str(program))
        _call(link, 11, text, arguments)
        _call(link, 9, text, str(folder))
        _call(link, 7, text, NAME)
        _call(link, 17, (ctypes.c_wchar_p, ctypes.c_int), str(icon), 0)
        # Same identity as the running window, so that pinning it to the taskbar works.
        store = ask(link, "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
        key = _PropertyKey(_GUID.of("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5)
        value = _PropVariant(vt=31, text=APP_ID)
        _call(store, 6, (ctypes.c_void_p, ctypes.c_void_p), ctypes.byref(key), ctypes.byref(value))
        _call(store, 7, ())
        file = ask(link, "0000010B-0000-0000-C000-000000000046")
        _call(file, 6, (ctypes.c_wchar_p, wintypes.BOOL), str(path), True)
    finally:
        for pointer in reversed(opened):
            if pointer:
                table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(pointer)


def _notify_shell() -> None:
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # associations changed
