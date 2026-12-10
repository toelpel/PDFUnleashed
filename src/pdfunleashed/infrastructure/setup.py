"""Setting PDF Unleashed up for the current user, from inside the portable folder.

There is no installer program: the only executable is python.org's signed pythonw.exe (ADR-0003).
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

APP_ID = "PDFUnleashed.App"
PROG_ID = "PDFUnleashed.Document"
NAME = "PDF Unleashed"
MODULE = ("-m", "pdfunleashed.app")
_STARTER = Path("runtime") / "pythonw.exe"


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
    registry: str = "Software"  # below HKEY_CURRENT_USER

    @property
    def shortcut(self) -> Path:
        return self.menu / f"{NAME}.lnk"

    @property
    def classes(self) -> str:
        return rf"{self.registry}\Classes"

    @property
    def uninstall(self) -> str:
        return rf"{self.registry}\Microsoft\Windows\CurrentVersion\Uninstall\PDFUnleashed"


def portable_root() -> Path | None:
    """The folder of the packaged program, None when running from source."""
    root = Path(sys.executable).resolve().parent.parent
    ours = (root / _STARTER).is_file() and (root / "app" / "pdfunleashed").is_dir()
    return root if ours else None


def is_installed(places: Places | None = None) -> bool:
    return ((places or Places()).target / _STARTER).is_file()


def runs_installed(places: Places | None = None) -> bool:
    root = portable_root()
    return root is not None and root == (places or Places()).target.resolve()


# ------------------------------------------------------------------ install
def install(root: Path, places: Places | None = None) -> Path:
    """Copy the program into the profile and register it. Returns its folder.

    Raises OSError with the old installation untouched, e.g. because it is running.
    """
    places = places or Places()
    target = places.target
    if root.resolve() != target.resolve():
        target.parent.mkdir(parents=True, exist_ok=True)
        fresh = target.with_name(f"{target.name}.new-{uuid.uuid4().hex[:6]}")
        old = target.with_name(f"{target.name}.old-{uuid.uuid4().hex[:6]}")
        try:
            shutil.copytree(root, fresh)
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
    _register(places)
    return target


def _register(places: Places) -> None:
    starter = places.target / _STARTER
    icon = places.target / f"{NAME}.ico"
    places.menu.mkdir(parents=True, exist_ok=True)
    create_shortcut(
        places.shortcut, starter, subprocess.list2cmdline(MODULE), places.target,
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
    for name, value in (
        ("DisplayName", NAME), ("DisplayIcon", str(icon)), ("Publisher", NAME),
        ("InstallLocation", str(places.target)), ("UninstallString", f"{command} --uninstall"),
    ):  # fmt: skip
        _set(places.uninstall, name, value)
    for name in ("NoModify", "NoRepair"):
        _set(places.uninstall, name, 1)
    _notify_shell()


def _set(key: str, name: str, value: str | int) -> None:
    kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, access=winreg.KEY_WRITE) as handle:
        winreg.SetValueEx(handle, name, 0, kind, value)


# ------------------------------------------------------------------ uninstall
def unregister(places: Places | None = None) -> None:
    places = places or Places()
    places.shortcut.unlink(missing_ok=True)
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
    if target.name != NAME or not (target / _STARTER).is_file() or '"' in str(target):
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
