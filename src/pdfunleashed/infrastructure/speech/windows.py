"""Speaking with the voices Windows brings along (SAPI 5). Nothing leaves the computer.

The few COM calls needed are made with ctypes; that saves a dependency. Only to be used from the
thread of the window, where Qt has set up COM.
"""

from __future__ import annotations

import contextlib
import ctypes
import winreg
from ctypes import POINTER, byref, c_int, c_long, c_ulong, c_ushort, c_void_p, c_wchar_p
from dataclasses import dataclass
from uuid import UUID

_VOICE = "96749377-3391-11D2-9EE3-00C04F797396", "6C44DF74-72B9-4992-A1EC-EF996E0422D4"
_TOKEN = "EF411752-3736-4CB4-9C8C-8EF4CCB58EFE", "14056589-E16C-11D2-BB90-00C04F8EE6C0"
_PLACES = (
    r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens",
    r"SOFTWARE\Microsoft\Speech\Voices\Tokens",
)
_ASYNC, _PURGE, _PLAIN = 1, 2, 16
_RELEASE = 2
# Slots of ISpVoice and ISpObjectToken in their tables of functions.
_PAUSE, _RESUME, _SET_VOICE, _SPEAK, _STATUS, _RATE, _VOLUME = 15, 16, 18, 20, 22, 28, 30
_SET_ID = 15


class SpeechError(Exception):
    pass


class _Status(ctypes.Structure):
    _fields_ = [
        ("stream", c_ulong), ("queued", c_ulong), ("result", c_long), ("state", c_ulong),
        ("word", c_ulong), ("word_len", c_ulong), ("sentence", c_ulong), ("sentence_len", c_ulong),
        ("bookmark", c_long), ("phoneme", c_ushort), ("viseme", c_int), ("r1", c_ulong),
        ("r2", c_ulong),
    ]  # fmt: skip


@dataclass(frozen=True, slots=True)
class Voice:
    id: str
    name: str
    language: str  # "de", "fr" …


def voices() -> list[Voice]:
    """The voices on this computer, each one once."""
    found: dict[str, Voice] = {}
    for place in _PLACES:
        with (
            contextlib.suppress(OSError),
            winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place) as key,
        ):
            for i in range(winreg.QueryInfoKey(key)[0]):
                token = winreg.EnumKey(key, i)
                with contextlib.suppress(OSError, ValueError), winreg.OpenKey(key, token) as entry:
                    with winreg.OpenKey(entry, "Attributes") as attributes:
                        codes = winreg.QueryValueEx(attributes, "Language")[0]
                        name = winreg.QueryValueEx(attributes, "Name")[0]
                    name = name.removeprefix("Microsoft ").removesuffix(" Desktop")
                    language = _language(int(codes.split(";")[0], 16))
                    path = chr(92).join(("HKEY_LOCAL_MACHINE", place, token))
                    found.setdefault(name, Voice(path, name, language))
    return sorted(found.values(), key=lambda v: (v.language, v.name))


def _language(code: int) -> str:
    buffer = ctypes.create_unicode_buffer(9)
    ctypes.windll.kernel32.GetLocaleInfoW(code, 0x59, buffer, 9)  # ISO 639
    return buffer.value


def _make(ids: tuple[str, str]) -> c_void_p:
    cls, interface = (ctypes.create_string_buffer(UUID(i).bytes_le, 16) for i in ids)
    out = c_void_p()
    ole = ctypes.windll.ole32
    ole.CoInitialize(None)  # already done by Qt, then this does nothing
    if ole.CoCreateInstance(cls, None, 23, interface, byref(out)) or not out:
        raise SpeechError
    return out


def _call(thing: c_void_p, slot: int, *args, kinds=()) -> int:
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p)))[0]
    return ctypes.WINFUNCTYPE(c_long, c_void_p, *kinds)(table[slot])(thing, *args)


class Speaker:
    def __init__(self) -> None:
        self._voice = _make(_VOICE)

    def close(self) -> None:
        if self._voice:
            self.stop()
            _call(self._voice, _RELEASE)
            self._voice = None

    def set_voice(self, voice: Voice) -> None:
        token = _make(_TOKEN)
        try:
            problem = _call(token, _SET_ID, None, voice.id, 0,
                            kinds=(c_wchar_p, c_wchar_p, c_int))  # fmt: skip
            if problem or _call(self._voice, _SET_VOICE, token, kinds=(c_void_p,)):
                raise SpeechError
        finally:
            _call(token, _RELEASE)

    def set_rate(self, rate: int) -> None:
        """-10 (slow) to 10 (fast)."""
        _call(self._voice, _RATE, rate, kinds=(c_long,))

    def set_volume(self, volume: int) -> None:
        _call(self._voice, _VOLUME, volume, kinds=(c_ushort,))

    def speak(self, text: str) -> None:
        flags = _ASYNC | _PURGE | _PLAIN
        if _call(self._voice, _SPEAK, text, flags, None, kinds=(c_wchar_p, c_ulong, c_void_p)) < 0:
            raise SpeechError

    def stop(self) -> None:
        self.resume()
        _call(self._voice, _SPEAK, "", _ASYNC | _PURGE, None,
              kinds=(c_wchar_p, c_ulong, c_void_p))  # fmt: skip

    def pause(self) -> None:
        _call(self._voice, _PAUSE)

    def resume(self) -> None:
        _call(self._voice, _RESUME)

    def status(self) -> tuple[bool, int, int]:
        """Whether it has finished; place and length of the word being said."""
        s = _Status()
        if _call(self._voice, _STATUS, byref(s), None, kinds=(c_void_p, c_void_p)):
            raise SpeechError
        return s.state == 1, s.word, s.word_len
