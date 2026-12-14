"""Doing the same thing to many files (PRD X04).

Every file is opened in the worker, checked, changed and written as a new file. The originals are
never touched. The check alone is the dry run; it happens as soon as a file is in the list.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from pdfunleashed.domain.ocr import level
from pdfunleashed.infrastructure.worker.client import WorkerClient

from .archive_dialog import blocker_text
from .page_dialogs import bates_item, safe_name, split_parts
from .recognition import Recognition

TIMEOUT_MS = 600_000
KINDS = ("shrink", "pdfa", "ocr", "rotate", "bates", "split", "images", "text", "word", "names")
MM = 72 / 25.4
NEW, CHECKING, READY, REFUSED, RUNNING, DONE, FAILED = range(7)


@dataclass
class Item:
    path: Path
    state: int = NEW
    text: str = ""
    made: list[Path] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)  # as the worker describes them
    signed: bool = False
    blocked: str = ""
    name: str = ""  # suggested after the content

    @property
    def count(self) -> int:
        return len(self.pages)


def free_name(path: Path, taken: set[Path]) -> Path:
    """A name that neither exists nor is about to be used."""
    out, n = path, 2
    while out.exists() or out in taken:
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    taken.add(out)
    return out


class Batch(QObject):
    """Works through ``items`` one after the other."""

    changed = Signal()
    finished = Signal()

    def __init__(self, worker: WorkerClient, recogniser: Callable[[], WorkerClient], store):
        super().__init__()
        self._worker, self._recogniser, self._store = worker, recogniser, store
        self.items: list[Item] = []
        self.kind, self.options, self.folder = "shrink", {}, None
        self.running = False
        self._session = ""  # what is open at the moment
        self._working = None
        self._recognition: Recognition | None = None
        self._taken: set[Path] = set()
        self._todo: list[Item] = []
        worker.restarted.connect(self._restarted)

    # ------------------------------------------------------------ files
    def add(self, paths: list[Path]) -> None:
        known = {i.path for i in self.items}
        for path in paths:
            path = path.resolve()
            if path not in known and path.suffix.lower() == ".pdf":
                known.add(path)
                self.items.append(Item(path))
        self.changed.emit()
        self._check_next()

    def remove(self, items: list[Item]) -> None:
        self.items = [i for i in self.items if i not in items]
        if self.kind == "bates" and not self.running:  # the numbers of the files below move up
            for item in self.items:
                if item.state in (READY, REFUSED) and item.pages:
                    self._judge(item)
        self.changed.emit()

    def set_kind(self, kind: str, options: dict) -> None:
        if (kind, options) != (self.kind, self.options):
            self.kind, self.options = kind, dict(options)
            if not self.running:
                for item in self.items:
                    if item.state in (READY, REFUSED, DONE, FAILED) and item.pages:
                        self._judge(item)
                self.changed.emit()

    # ------------------------------------------------------------ dry run
    def _check_next(self) -> None:
        if self._working or self.running:
            return
        item = next((i for i in self.items if i.state == NEW), None)
        if item is None:
            self.changed.emit()
            return
        self._working = item
        item.state, item.text = CHECKING, self.tr("Wird geprüft …")
        self.changed.emit()
        self._open(item, lambda: self._checked(item), lambda text: self._refuse(item, text))

    def _checked(self, item: Item) -> None:
        def done(names: list[str]) -> None:
            item.name = safe_name(names[0]) if names else ""
            self._judge(item)
            self._close(self._check_next)

        self._worker.request(
            "names", {"session": self._session}, lambda names, _p: done(names),
            lambda *_: done([]), priority=3, group=self, timeout_ms=60_000,
        )  # fmt: skip

    def _refuse(self, item: Item, text: str) -> None:
        item.state, item.text = REFUSED, text
        self._close(self._check_next)

    def _judge(self, item: Item) -> None:
        """What would happen to this file."""
        pages = self.tr("1 Seite") if item.count == 1 else self.tr("{0} Seiten").format(item.count)
        problem = ""
        if self.kind in ("ocr", "rotate", "bates") and item.blocked:
            problem = item.blocked
        elif self.kind in ("shrink", "pdfa", "ocr", "rotate", "bates") and item.signed:
            problem = self.tr("Digital signiert. Die Signatur würde ungültig.")
        elif self.kind == "names":
            if item.name:
                pages = f"→ {item.name}.pdf"
            else:
                problem = self.tr("Kein Name gefunden. Bei Scans zuerst den Text erkennen.")
        elif self.kind == "bates" and item.count:
            first, last = self._bates_range(item)
            pages = f"{self._bates_text(first)} – {self._bates_text(last)}"
        elif self.kind == "split":
            try:
                count = len(self._parts(item))
                pages += ", " + self.tr("{0} neue Dateien").format(count)
            except ValueError as exc:
                problem = str(exc)
        item.made = []
        item.state = REFUSED if problem else READY
        ready = pages if self.kind == "names" else self.tr("Bereit, {0}").format(pages)
        item.text = problem or ready

    def _bates_range(self, item: Item) -> tuple[int, int]:
        """The numbers of this file: they go on from the files above it in the list."""
        first = self.options.get("start", 1)
        for other in self.items:
            if other is item:
                break
            if other.state != REFUSED:
                first += other.count
        return first, first + item.count - 1

    def _bates_text(self, number: int) -> str:
        o = self.options
        return f"{o.get('prefix', '')}{str(number).zfill(o.get('digits', 6))}"

    def ready(self) -> list[Item]:
        return [i for i in self.items if i.state == READY]

    # ------------------------------------------------------------ running
    def start(self, folder: Path | None) -> None:
        """``folder``: where the new files go; None: next to the originals."""
        self.folder, self.running = folder, True
        self._taken = set()
        self._todo = self.ready()
        self._next()

    def stop(self) -> None:
        """What is finished stays."""
        if not self.running:
            return
        self.running = False
        self._worker.cancel(self)
        if self._recognition:
            self._recognition.cancel()
            self._recognition = None
        if self._working:
            self._working.state, self._working.text = READY, self.tr("Abgebrochen")
        self._close(self._stopped)

    def _stopped(self) -> None:
        self.changed.emit()
        self.finished.emit()

    def _next(self) -> None:
        if not self.running:
            return
        if not self._todo:
            self.running = False
            self._stopped()
            return
        item = self._working = self._todo.pop(0)
        item.state, item.text = RUNNING, self.tr("Wird bearbeitet …")
        self.changed.emit()
        self._open(item, lambda: self._run(item), lambda text: self._end(item, text))

    def _end(self, item: Item, problem: str = "", text: str = "") -> None:
        if not self.running:
            return
        if problem:
            item.state, item.text = FAILED, problem
        else:
            item.state = DONE
            if len(item.made) == 1:
                name = item.made[0].name
                item.text = f"{name}: {text}" if text else name
            else:
                item.text = self.tr("{0} neue Dateien").format(len(item.made))
        self._close(self._next)

    def _target(self, item: Item, suffix: str, kind: str = ".pdf") -> Path:
        name = f"{item.path.stem} {suffix}".strip() + kind
        return free_name((self.folder or item.path.parent) / name, self._taken)

    def _run(self, item: Item) -> None:
        getattr(self, f"_run_{self.kind}")(item)

    def _run_shrink(self, item: Item) -> None:
        level_ = self.options["level"]

        def made(sizes: dict) -> None:
            if sizes["after"] >= sizes["before"]:
                item.state = DONE
                item.text = self.tr("Wird nicht kleiner, keine neue Datei")
                self._close(self._next)
                return
            from .shrink_dialog import size_text

            path = self._target(item, self.tr("klein"))
            text = f"{size_text(sizes['after'])} / {size_text(sizes['before'])}"
            self._save(item, "optimise_save", {"level": level_}, path, text)

        self._ask(item, "optimise", {"level": level_}, made)

    def _run_rotate(self, item: Item) -> None:
        args = {"kind": "rotate", "pages": list(range(item.count)),
                "degrees": self.options["degrees"]}  # fmt: skip
        path = self._target(item, self.tr("gedreht"))
        self._ask(
            item, "change", args, lambda _r: self._save(item, "save", {"overwrite": True}, path)
        )

    def _run_bates(self, item: Item) -> None:
        first, _last = self._bates_range(item)
        look = {"size": 10, "margin": 12 * MM, "color": "#000000", "family": "sans"}
        bates = bates_item(self.options.get("prefix", ""), "", self.options.get("digits", 6),
                           "br", look)  # fmt: skip
        args = {"kind": "repeat", "pages": list(range(item.count)), "role": "bates",
                "items": [bates], "start": first}  # fmt: skip
        path = self._target(item, self._bates_text(first))
        self._ask(
            item, "change", args, lambda _r: self._save(item, "save", {"overwrite": True}, path)
        )

    def _run_pdfa(self, item: Item) -> None:
        def looked(found: dict) -> None:
            if found["blockers"]:
                self._end(item, blocker_text(found["blockers"]))
                return
            path = self._target(item, "PDF-A")
            self._save(item, "archive_copy", {}, path, f"PDF/A-{found['part']}b")

        self._ask(item, "archive", {}, looked)

    def _run_text(self, item: Item) -> None:
        path = self._target(item, "", ".txt")
        self._save(item, "export_text", {"pages": list(range(item.count))}, path)

    def _run_word(self, item: Item) -> None:
        path = self._target(item, "", ".docx")
        self._save(item, "export_word", {"pages": list(range(item.count))}, path)

    def _run_names(self, item: Item) -> None:
        path = free_name((self.folder or item.path.parent) / f"{item.name}.pdf", self._taken)
        self._save(item, "save", {"overwrite": True}, path)

    def _run_images(self, item: Item) -> None:
        digits = len(str(item.count))
        kind = self.options["format"]
        jobs = [
            ("export_image", {"page": n, "dpi": self.options["dpi"]},
             self._target(item, f"{n + 1:0{digits}}", f".{kind}"))
            for n in range(item.count)
        ]  # fmt: skip
        self._each(item, jobs)

    def _parts(self, item: Item) -> list[tuple[str, list[int]]]:
        return split_parts(item.path.stem, item.count, "every", self.options.get("every", 1))

    def _run_split(self, item: Item) -> None:
        jobs = [
            ("extract", {"pages": pages},
             free_name((self.folder or item.path.parent) / f"{name}.pdf", self._taken))
            for name, pages in self._parts(item)
        ]  # fmt: skip
        self._each(item, jobs)

    def _run_ocr(self, item: Item) -> None:
        run = self._recognition = Recognition(self._worker, self._recogniser, self._session)

        def progress() -> None:
            if run is not self._recognition:
                return
            if run.running:
                at = run.total - len(run.queue) + 1
                item.text = self.tr("Seite {0} von {1} wird erkannt …").format(at, run.total)
                self.changed.emit()
                return
            self._recognition = None
            words = run.found(item.pages)
            problem = run.problem or next(
                (r.problem for r in run.results.values() if r.problem), ""
            )
            if problem:
                self._end(item, problem)
            elif not words:
                item.state = DONE
                item.text = self.tr("Nichts zu erkennen, keine neue Datei")
                self._close(self._next)
            else:
                unsure = sum(level(w) != "good" for _, found in words for w in found)
                note = self.tr("{0} unsichere Wörter").format(unsure) if unsure else ""
                path = self._target(item, self.tr("durchsuchbar"))
                self._ask(
                    item, "change", {"kind": "ocr", "pages": words},
                    lambda _r: self._save(item, "save", {"overwrite": True}, path, note),
                )  # fmt: skip

        run.changed.connect(progress)
        run.start(item.pages)

    def _each(self, item: Item, jobs: list[tuple[str, dict, Path]]) -> None:
        if not jobs:
            self._end(item)
            return
        (op, args, path), *rest = jobs

        def made(_result) -> None:
            item.made.append(path)
            self._each(item, rest)

        done = len(item.made)
        if rest:
            item.text = self.tr("Datei {0} von {1} …").format(done + 1, done + len(jobs))
            self.changed.emit()
        self._ask(item, op, {**args, "path": str(path)}, made)

    def _save(self, item: Item, op: str, args: dict, path: Path, text: str = "") -> None:
        def made(_result) -> None:
            item.made.append(path)
            self._end(item, text=text)

        self._ask(item, op, {**args, "path": str(path)}, made)

    # ------------------------------------------------------------ worker
    def _ask(self, item: Item, op: str, args: dict, done: Callable[[dict], None]) -> None:
        self._worker.request(
            op, {"session": self._session, **args}, lambda r, _p: done(r),
            lambda _code, text: self._end(item, text),
            priority=3, group=self, timeout_ms=TIMEOUT_MS,
        )  # fmt: skip

    def _open(self, item: Item, done: Callable[[], None], failed: Callable[[str], None]) -> None:
        self._session = uuid.uuid4().hex
        self._place = self._store.new_folder()
        if not item.made:
            item.made = []

        def opened(result: dict, _payload) -> None:
            item.pages = result["pages"]
            item.signed, item.blocked = result["signed"], result["blocked"] or ""
            done()

        def wrong(code: str, message: str) -> None:
            if code == "password_required":
                message = self.tr("Braucht ein Passwort.")
            failed(message)

        args = {"session": self._session, "path": str(item.path), "folder": str(self._place),
                "password": None}  # fmt: skip
        self._worker.request("open", args, opened, wrong, priority=3, group=self, timeout_ms=60_000)

    def _close(self, then: Callable[[], None]) -> None:
        session, self._session, self._working = self._session, "", None
        place = getattr(self, "_place", None)
        self.changed.emit()

        def closed(*_args) -> None:
            if place:
                self._store.discard(place)
            QTimer.singleShot(0, self, then)

        self._place = None
        if session:
            self._worker.request("close", {"session": session}, closed, closed)
        else:
            closed()

    def _restarted(self) -> None:
        """The worker died, and with it what was open."""
        item, running = self._working, self.running
        if item is None:
            return
        self._worker.cancel(self)
        self._recognition = None
        item.state, item.text = FAILED, self.tr("Bei dieser Datei ist ein Fehler aufgetreten.")
        self._close(self._next if running else self._check_next)

    def release(self) -> None:
        self.running = False
        self._worker.cancel(self)
        if self._recognition:
            self._recognition.cancel()
            self._recognition = None
        if self._working:
            self._close(lambda: None)

    # ------------------------------------------------------------ report
    def report(self) -> str:
        names = {DONE: self.tr("Fertig"), FAILED: self.tr("Fehler"),
                 REFUSED: self.tr("Nicht möglich")}  # fmt: skip
        lines = []
        for item in self.items:
            lines.append(f"{names.get(item.state, self.tr('Offen'))}\t{item.path}\t{item.text}")
            lines += [f"\t→ {path}" for path in item.made]
        return "\n".join(lines) + "\n"
