"""Other running copies of the program: finding them and asking them to close."""

from __future__ import annotations

import ctypes
import os
import time
from collections.abc import Callable, Iterable
from ctypes import wintypes
from pathlib import Path

_QUERY, _TERMINATE, _SYNCHRONIZE = 0x1000, 0x0001, 0x100000
_WM_CLOSE, _GW_OWNER = 0x0010, 4
_kernel, _user = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
for _f in (_kernel.CloseHandle, _kernel.WaitForSingleObject, _kernel.TerminateProcess):
    _f.argtypes = (wintypes.HANDLE, wintypes.DWORD)[: 1 if _f is _kernel.CloseHandle else 2]
_kernel.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
)  # fmt: skip
_user.GetWindow.restype = wintypes.HWND
_user.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
_user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_EACH = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def image(pid: int) -> Path | None:
    """The executable a process runs, where it is now. None if it ended or is not ours to see."""
    handle = _kernel.OpenProcess(_QUERY, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        text = ctypes.create_unicode_buffer(size.value)
        done = _kernel.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size))
        return Path(text.value) if done else None
    finally:
        _kernel.CloseHandle(handle)


def same_program(pid: int) -> bool:
    """Whether the process runs from the same folder as this one."""
    mine, other = image(os.getpid()), image(pid)
    return other is None or mine is None or _key(other.parent) == _key(mine.parent)


def running_in(folder: Path) -> list[int]:
    """Processes started from below ``folder``, or from where an update has moved it to."""
    base = _key(folder)
    found = []
    for pid in _all():
        if pid == os.getpid() or not (path := image(pid)):
            continue
        name = _key(path)
        if name.startswith((base + os.sep, base + ".old-")):
            found.append(pid)
    return found


def _key(path: Path) -> str:
    return os.path.normcase(path.resolve())


def _all() -> Iterable[int]:
    pids, used = (wintypes.DWORD * 16384)(), wintypes.DWORD()
    _kernel.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used))
    return [p for p in pids[: used.value // ctypes.sizeof(wintypes.DWORD)] if p]


def _windows(pids: list[int]) -> list[int]:
    found: list[int] = []

    @_EACH
    def each(window, _):
        pid = wintypes.DWORD()
        _user.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
        if (
            pid.value in pids
            and _user.IsWindowVisible(wintypes.HWND(window))
            and not _user.GetWindow(window, _GW_OWNER)
        ):
            found.append(window)
        return True

    _user.EnumWindows(each, 0)
    return found


def _alive(pids: Iterable[int]) -> list[int]:
    return [p for p in pids if _ended(p, 0) is False]


def _ended(pid: int, wait_ms: int) -> bool:
    handle = _kernel.OpenProcess(_SYNCHRONIZE, False, pid)
    if not handle:
        return True
    try:
        return _kernel.WaitForSingleObject(handle, wait_ms) == 0
    finally:
        _kernel.CloseHandle(handle)


def close(pids: list[int], patience_s: float = 60, idle: Callable[[], None] = lambda: None) -> bool:
    """Close their windows as the user would, so that unsaved work is asked about.

    What has no window (any more) has nothing left to ask and is ended. False if a window stayed.
    """
    for window in _windows(pids):
        _user.PostMessageW(window, _WM_CLOSE, 0, 0)
    until, quiet = time.monotonic() + patience_s, 0.0
    while pids := _alive(pids):
        idle()
        time.sleep(0.1)
        if _windows(pids):
            quiet = 0.0
            if time.monotonic() > until:
                return False
            continue
        quiet += 0.1
        if quiet > 3:  # enough for an orderly end
            for pid in pids:
                _end(pid)
            return not _alive(pids)
    return True


def _end(pid: int) -> None:
    handle = _kernel.OpenProcess(_TERMINATE | _SYNCHRONIZE, False, pid)
    if handle:
        _kernel.TerminateProcess(handle, 1)
        _kernel.WaitForSingleObject(handle, 5000)
        _kernel.CloseHandle(handle)
