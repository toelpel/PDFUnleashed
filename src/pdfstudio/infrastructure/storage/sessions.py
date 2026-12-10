"""Where working copies live, and which of them a crashed run left behind.

<root>/<run>/lock      held open and locked while that run is alive
<root>/<run>/<n>/      one working copy per open document
"""

from __future__ import annotations

import itertools
import msvcrt
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from .working_copy import WorkingCopy


@dataclass(frozen=True)
class Orphan:
    folder: Path
    source: Path


class SessionStore:
    def __init__(self, root: Path):
        self._root = root
        self._run = root / uuid.uuid4().hex
        self._run.mkdir(parents=True)
        self._numbers = itertools.count(1)
        self._locks = [self._lock(self._run)]
        self._adopted: list[Path] = []

    @staticmethod
    def _lock(run: Path):
        """The locked file, or None if another running instance owns the folder."""
        try:
            f = (run / "lock").open("a+b")
        except OSError:
            return None
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close()
            return None
        return f

    def new_folder(self) -> Path:
        return self._run / str(next(self._numbers))

    def orphans(self) -> list[Orphan]:
        """Unsaved documents of crashed runs. Leftovers without changes are deleted."""
        found = []
        for run in sorted(p for p in self._root.iterdir() if p.is_dir() and p != self._run):
            if not (lock := self._lock(run)):
                continue
            here = []
            for folder in (p for p in run.iterdir() if p.is_dir()):
                try:
                    state = WorkingCopy.read_state(folder)
                except OSError, ValueError, KeyError, TypeError:
                    continue
                if state.pos != state.saved and (folder / "work.pdf").is_file():
                    here.append(Orphan(folder, Path(state.source)))
            if here:
                self._locks.append(lock)
                self._adopted.append(run)
                found += here
            else:
                lock.close()
                shutil.rmtree(run, ignore_errors=True)
        return found

    def others_running(self) -> bool:
        for run in (p for p in self._root.iterdir() if p.is_dir() and p != self._run):
            lock = self._lock(run)
            if lock is None:
                return True
            lock.close()
        return False

    @staticmethod
    def discard(folder: Path) -> None:
        shutil.rmtree(folder, ignore_errors=True)

    def close(self) -> None:
        for lock in self._locks:
            if lock:
                lock.close()
        shutil.rmtree(self._run, ignore_errors=True)
        for run in self._adopted:
            if run.is_dir() and not any(p.is_dir() for p in run.iterdir()):
                shutil.rmtree(run, ignore_errors=True)
