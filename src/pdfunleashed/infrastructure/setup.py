"""Setting PDF Unleashed up for the current user, from inside the portable folder.

``PDF-Unleashed-Setup.exe`` only unpacks that folder and starts ``install`` from it (ADR-0008).
Everything lands in the user's own profile and registry hive, so no administrator is needed.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import json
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
RECORD = "install.json"  # in the program folder: how it was installed, for updates and removal
POLICY = "policy.json"  # in the program folder: what an administrator decided for everybody
KEPT = ("models", POLICY)  # stay in the program folder when a new version replaces it


class NotOurs(OSError):
    """The chosen folder holds other files: it is never replaced."""


def _desktop() -> Path:
    """Asked of Windows, because OneDrive may have moved it."""
    out = ctypes.c_wchar_p()
    folder = _GUID.of("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")
    ctypes.oledll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(out))
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def _public_desktop() -> Path:
    out = ctypes.c_wchar_p()
    folder = _GUID.of("C4AA340D-F20F-4863-AFEF-F87EF2E6BA25")
    ctypes.oledll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(out))
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def _profile(name: str, *rest: str) -> Path:
    return Path(os.environ[name]).joinpath(*rest)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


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
    registry: str = "Software"  # below the hive
    hive: int = winreg.HKEY_CURRENT_USER  # HKEY_LOCAL_MACHINE: for all users

    @classmethod
    def machine(cls, target: Path | None = None) -> Places:
        """For every user of the computer; needs an administrator."""
        return cls(
            target or _profile("ProgramFiles", NAME),
            _profile("ProgramData", "Microsoft", "Windows", "Start Menu", "Programs"),
            _public_desktop(), "Software", winreg.HKEY_LOCAL_MACHINE,
        )  # fmt: skip

    @property
    def scope(self) -> str:
        return "machine" if self.hive == winreg.HKEY_LOCAL_MACHINE else "user"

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


def record(root: Path | None = None) -> dict:
    """How the program in ``root`` (by default this one) was installed; empty if it was not."""
    root = root or portable_root()
    try:
        found = json.loads((root / RECORD).read_text("utf-8")) if root else {}
    except OSError, ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def policy(root: Path | None = None) -> dict:
    """What the administrator set when installing: ``updates``, ``ai`` (False: off), ``language``."""
    root = root or portable_root()
    try:
        found = json.loads((root / POLICY).read_text("utf-8")) if root else {}
    except OSError, ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def places_of(root: Path) -> Places:
    """Where the installation in ``root`` put its shortcuts and registry entries."""
    if record(root).get("scope") == "machine":
        return Places.machine(root)
    return Places(target=root)


def runs_installed(places: Places | None = None) -> bool:
    """Installed for this user, so that it may replace itself with a new version. A copy
    installed for all users is updated by the administrator."""
    root = portable_root()
    if root is None:
        return False
    if found := record(root):
        return found.get("scope") == "user"
    return root == (places or Places()).target.resolve()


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
def install(
    root: Path, places: Places | None = None, *, desktop: bool = False, menu: bool = True,
    assoc: bool = True,
) -> Path:  # fmt: skip
    """Copy the program into its folder and register it. Returns the folder.

    Raises OSError with the old installation untouched, e.g. because it is running, and
    :class:`NotOurs` for a folder that holds something else.
    """
    places = places or Places()
    target = places.target
    if target.is_dir() and not (target / STARTER).is_file() and any(target.iterdir()):
        raise NotOurs(f"{target} is not empty")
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
            shutil.copytree(root, fresh, ignore=shutil.ignore_patterns(RECORD))
            if others(places):  # started in the meantime
                raise PermissionError(f"{NAME} is running")
            if target.exists():
                os.replace(target, old)  # fails as a whole while the program is running
            for name in KEPT:  # models and rules stay; renaming them costs nothing
                if (old / name).exists() and not (fresh / name).exists():
                    os.replace(old / name, fresh / name)
            try:
                os.replace(fresh, target)
            except OSError:
                for name in KEPT:
                    if (fresh / name).exists() and not (old / name).exists():
                        os.replace(fresh / name, old / name)
                if old.exists():
                    os.replace(old, target)
                raise
        finally:
            shutil.rmtree(fresh, ignore_errors=True)
            shutil.rmtree(old, ignore_errors=True)
    (target / RECORD).write_text(json.dumps(
        {"scope": places.scope, "desktop": desktop, "menu": menu, "assoc": assoc}
    ), "utf-8")  # fmt: skip
    _register(places, desktop=desktop, menu=menu, assoc=assoc)
    return target


def _register(places: Places, *, desktop: bool = False, menu: bool = True,
              assoc: bool = True) -> None:  # fmt: skip
    starter = places.target / STARTER
    icon = places.target / f"{NAME}.ico"
    places.shortcut.unlink(missing_ok=True)
    places.desktop_shortcut.unlink(missing_ok=True)
    links = [*([places.shortcut] if menu else []), *([places.desktop_shortcut] if desktop else [])]
    for link in links:
        link.parent.mkdir(parents=True, exist_ok=True)
        create_shortcut(
            link, starter, subprocess.list2cmdline(MODULE), places.target,
            icon if icon.is_file() else starter,
        )  # fmt: skip
    command = f'"{starter}" {" ".join(MODULE)}'
    _set = functools.partial(_set_in, places.hive)
    if assoc:
        _associate(places, command, icon)
    else:
        _unassociate(places)
    for name, value in (
        ("DisplayName", NAME), ("DisplayIcon", str(icon)), ("Publisher", NAME),
        ("InstallLocation", str(places.target)), ("UninstallString", f"{command} --uninstall"),
        ("QuietUninstallString", f"{command} --uninstall --quiet"),
    ):  # fmt: skip
        _set(places.uninstall, name, value)
    if number := version(places.target):
        _set(places.uninstall, "DisplayVersion", number)
    for name in ("NoModify", "NoRepair"):
        _set(places.uninstall, name, 1)
    _notify_shell()


def _associate(places: Places, command: str, icon: Path) -> None:
    _set = functools.partial(_set_in, places.hive)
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


def _set_in(hive: int, key: str, name: str, value: str | int) -> None:
    kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
    with winreg.CreateKeyEx(hive, key, access=winreg.KEY_WRITE) as handle:
        winreg.SetValueEx(handle, name, 0, kind, value)


def _set(key: str, name: str, value: str | int) -> None:
    _set_in(winreg.HKEY_CURRENT_USER, key, name, value)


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
def _unassociate(places: Places) -> None:
    _delete_tree(rf"{places.registry}\PDFUnleashed", places.hive)
    with (
        contextlib.suppress(OSError),
        winreg.OpenKey(
            places.hive, rf"{places.registry}\RegisteredApplications", 0, winreg.KEY_WRITE,
        ) as key,
    ):  # fmt: skip
        winreg.DeleteValue(key, NAME)
    _delete_tree(rf"{places.classes}\{PROG_ID}", places.hive)
    with (
        contextlib.suppress(OSError),
        winreg.OpenKey(
            places.hive, rf"{places.classes}\.pdf\OpenWithProgids", 0, winreg.KEY_WRITE,
        ) as key,
    ):  # fmt: skip
        winreg.DeleteValue(key, PROG_ID)


def unregister(places: Places | None = None) -> None:
    places = places or Places()
    places.shortcut.unlink(missing_ok=True)
    places.desktop_shortcut.unlink(missing_ok=True)
    _unassociate(places)
    _delete_tree(places.uninstall, places.hive)
    _notify_shell()


def _delete_tree(key: str, hive: int = winreg.HKEY_CURRENT_USER) -> None:
    try:
        with winreg.OpenKey(hive, key) as handle:
            children = [winreg.EnumKey(handle, i) for i in range(winreg.QueryInfoKey(handle)[0])]
    except OSError:
        return
    for child in children:
        _delete_tree(rf"{key}\{child}", hive)
    winreg.DeleteKey(hive, key)


def remove_folder_later(places: Places | None = None) -> None:
    """Delete the program folder once this process, which runs from it, has ended."""
    target = (places or Places()).target.resolve()
    ours = target.name == NAME or (target / RECORD).is_file()  # a folder chosen when installing
    if not ours or not (target / STARTER).is_file() or '"' in str(target) or len(target.parts) < 3:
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
