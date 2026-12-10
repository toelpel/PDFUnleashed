"""Private working copy of one PDF with undo history on disk (ADR-0004).

Every change is an incremental PDF update *appended* to ``work.pdf``. Undo cuts the file back to
its earlier length; redo appends the kept bytes again. The same files are the crash recovery:
``state.json`` is replaced atomically and names the length that is valid, so whatever a crash left
behind is cut off or re-appended by :meth:`_restore`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_STEPS = 50
MAX_BYTES = 512 * 2**20
_VERSION = 1


def fingerprint(path: Path) -> dict:
    """Identity of a file: cheap stat values plus a hash for when those differ."""
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    st = path.stat()
    return {"size": st.st_size, "mtime": st.st_mtime_ns, "sha256": digest}


def unchanged(path: Path, known: dict) -> bool:
    st = path.stat()
    if st.st_size != known["size"]:
        return False
    return st.st_mtime_ns == known["mtime"] or fingerprint(path)["sha256"] == known["sha256"]


@dataclass
class Step:
    label: str
    end: int  # length of work.pdf after this step
    file: str  # the appended bytes, for redo
    pages: list[int] = field(default_factory=list)  # xrefs of pages that look different


@dataclass
class State:
    source: str
    known: dict  # fingerprint of the source as last opened or saved
    base: int  # length of work.pdf before the first step
    pos: int = 0  # steps[:pos] are applied
    saved: int = 0  # value of pos at the last save, -1 if it can no longer be reached
    serial: int = 0
    steps: list[Step] = field(default_factory=list)
    v: int = _VERSION


class WorkingCopy:
    def __init__(self, folder: Path, state: State):
        self.folder, self.state = folder, state

    @property
    def path(self) -> Path:
        return self.folder / "work.pdf"

    # ------------------------------------------------------------ lifecycle
    @classmethod
    def create(cls, folder: Path, source: Path) -> WorkingCopy:
        folder.mkdir(parents=True, exist_ok=True)
        work = folder / "work.pdf"
        shutil.copyfile(source, work)
        known = fingerprint(work)
        known["mtime"] = source.stat().st_mtime_ns
        copy = cls(folder, State(str(source), known, known["size"]))
        copy._write()
        return copy

    @classmethod
    def load(cls, folder: Path) -> WorkingCopy:
        copy = cls(folder, cls.read_state(folder))
        copy._restore()
        return copy

    @staticmethod
    def exists(folder: Path) -> bool:
        return (folder / "state.json").is_file()

    @staticmethod
    def read_state(folder: Path) -> State:
        """Raises OSError, ValueError, KeyError or TypeError if the file is unusable."""
        raw = json.loads((folder / "state.json").read_text("utf-8"))
        if raw["v"] != _VERSION:
            raise ValueError("unknown state version")
        raw["steps"] = [Step(**s) for s in raw["steps"]]
        return State(**raw)

    def _restore(self) -> None:
        want, have = self.length, self.path.stat().st_size
        if have > want:
            os.truncate(self.path, want)
        elif have < want:  # crashed between cutting the file and writing the state
            start = self.state.base
            for step in self.state.steps[: self.state.pos]:
                if have < step.end:
                    os.truncate(self.path, start)
                    self._append(step)
                start = step.end
        if self.path.stat().st_size != want:
            raise ValueError("working copy is incomplete")

    def _write(self) -> None:
        tmp = self.folder / "state.tmp"
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(asdict(self.state), f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.folder / "state.json")

    # ------------------------------------------------------------ history
    @property
    def length(self) -> int:
        s = self.state
        return s.steps[s.pos - 1].end if s.pos else s.base

    @property
    def dirty(self) -> bool:
        return self.state.pos != self.state.saved

    @property
    def untouched(self) -> bool:
        """The content is still byte for byte the opened file."""
        return self.path.stat().st_size == self.state.known["size"] and not self.state.steps

    @property
    def undo_label(self) -> str | None:
        return self.state.steps[self.state.pos - 1].label if self.state.pos else None

    @property
    def redo_label(self) -> str | None:
        s = self.state
        return s.steps[s.pos].label if s.pos < len(s.steps) else None

    def rebase(self, rewritten: Path) -> None:
        """Replace the content by an equivalent file that supports incremental updates."""
        assert not self.state.steps
        os.replace(rewritten, self.path)
        self.state.base = self.path.stat().st_size
        self._write()

    def commit(self, label: str, pages: Sequence[int] = ()) -> None:
        """Record what was appended to work.pdf since the last step."""
        s = self.state
        start, end = self.length, self.path.stat().st_size
        if end <= start:
            raise ValueError("nothing was appended")
        s.serial += 1
        name = f"step-{s.serial}.bin"
        with self.path.open("rb") as src, (self.folder / name).open("wb") as dst:
            src.seek(start)
            shutil.copyfileobj(src, dst, 2**20)
        obsolete = [st.file for st in s.steps[s.pos :]]
        del s.steps[s.pos :]
        if s.saved > s.pos:
            s.saved = -1
        s.steps.append(Step(label, end, name, list(pages)))
        s.pos += 1
        while len(s.steps) > 1 and (len(s.steps) > MAX_STEPS or end - s.base > MAX_BYTES):
            first = s.steps.pop(0)
            obsolete.append(first.file)
            s.base, s.pos, s.saved = first.end, s.pos - 1, max(-1, s.saved - 1)
        self._write()
        for old in obsolete:
            (self.folder / old).unlink(missing_ok=True)

    def rollback(self) -> None:
        """Drop everything appended since the last commit."""
        self._restore()

    def undo(self) -> None:
        self.state.pos -= 1
        self._write()
        os.truncate(self.path, self.length)

    def redo(self) -> None:
        self._append(self.state.steps[self.state.pos])
        self.state.pos += 1
        self._write()

    def _append(self, step: Step) -> None:
        with (self.folder / step.file).open("rb") as src, self.path.open("ab") as dst:
            shutil.copyfileobj(src, dst, 2**20)

    def mark_renamed(self, target: Path) -> None:
        self.state.source = str(target)
        self._write()

    def mark_saved(self, target: Path) -> None:
        s = self.state
        s.source, s.known, s.saved = str(target), fingerprint(target), s.pos
        self._write()
