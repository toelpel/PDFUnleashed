"""One running program per user: a second start hands its files to the first and ends.

They talk through a named pipe of Windows, which never leaves the computer. Only the same user may
write to it, and all that can be asked for is to open files.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import threading
from collections.abc import Callable
from multiprocessing.connection import Client, Connection, Listener
from pathlib import Path

from . import processes

PATIENCE_S = 4  # for an answer; then the second start goes its own way
MAX_BYTES = 1_000_000


def address(data: Path) -> str:
    session = ctypes.c_ulong()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    who = hashlib.sha256(f"{data}|{session.value}".encode()).hexdigest()[:16]
    return rf"\\.\pipe\PDFUnleashed-{who}"


class OtherCopy(Exception):
    """Another copy of the program is running: an older version, or one in another folder."""

    def __init__(self, pid: int):
        super().__init__(pid)
        self.pid = pid


def hand_over(where: str, files: list[Path], *, any_copy: bool = False) -> bool:
    """Give the files to the running program. False if there is none, or it does not answer.

    Raises OtherCopy if what runs is not this program but another copy of it.
    """
    try:
        with Client(where, "AF_PIPE") as pipe:
            if not pipe.poll(PATIENCE_S):
                return False
            # Only we, whom the user has just started, may let it come to the front.
            pid = int(pipe.recv_bytes(16))
            if not any_copy and not processes.same_program(pid):
                raise OtherCopy(pid)
            ctypes.windll.user32.AllowSetForegroundWindow(pid)
            pipe.send_bytes(json.dumps([str(f.absolute()) for f in files]).encode())
            return pipe.poll(PATIENCE_S) and pipe.recv_bytes(16) == b"ok"
    except OSError, EOFError, ValueError:
        return False


class Doorbell:
    """Waits for other starts. ``ring`` is called with their files, on a thread of its own."""

    def __init__(self, where: str, ring: Callable[[list[Path]], None]):
        self._ring = ring
        self._listener = Listener(where, "AF_PIPE")  # OSError if someone else has it
        threading.Thread(target=self._wait, daemon=True).start()

    def close(self) -> None:
        self._listener.close()

    def _wait(self) -> None:
        while True:
            try:
                pipe = self._listener.accept()
            except OSError, EOFError, AttributeError:
                return  # closed
            threading.Thread(target=self._serve, args=(pipe,), daemon=True).start()

    def _serve(self, pipe: Connection) -> None:
        try:
            with pipe:
                pipe.send_bytes(str(os.getpid()).encode())
                if not pipe.poll(PATIENCE_S):
                    return
                names = json.loads(pipe.recv_bytes(MAX_BYTES))
                if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                    return
                self._ring([Path(n) for n in names])
                pipe.send_bytes(b"ok")
                pipe.poll(PATIENCE_S)  # until the other side has read it and hangs up
        except OSError, EOFError, ValueError:
            pass
