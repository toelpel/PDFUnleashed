"""Recognising the text of one document in the background. Nothing changes in the PDF here."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from pdfunleashed.domain.ocr import bounds, level, without_native
from pdfunleashed.infrastructure.worker.client import WorkerClient

PAGE_TIMEOUT_MS = 180_000


@dataclass
class PageResult:
    key: tuple  # page id and how the page lay; the words only fit that
    words: list[dict] = field(default_factory=list)  # page as it is seen, points
    kind: str = "scan"
    turn: int = 0  # clockwise, until it would be upright
    problem: str = ""


def page_key(page: dict) -> tuple:
    return page["id"], page["rotation"], round(page["w"]), round(page["h"])


def _joined(old: list[dict], new: list[dict], clip: list[float]) -> list[dict]:
    """New words of a part of the page, in place of what was known there."""
    x0, y0, x1, y1 = clip
    kept = []
    for word in old:
        a, b, c, d = bounds(word["q"])
        if not (x0 <= (a + c) / 2 <= x1 and y0 <= (b + d) / 2 <= y1):
            kept.append(word)
    first = max((w["l"] for w in kept), default=-1) + 1
    return kept + [{**w, "l": w["l"] + first} for w in new]


class Recognition(QObject):
    changed = Signal()  # progress, or what is known

    def __init__(self, worker: WorkerClient, recogniser: Callable[[], WorkerClient], session: str):
        super().__init__()
        self._worker, self._recogniser, self._session = worker, recogniser, session
        self.results: dict[tuple, PageResult] = {}
        self.queue: list[dict] = []  # pages still to do; the first one is being worked on
        self.total = 0
        self.problem = ""  # why nothing can be recognised at all

    # ------------------------------------------------------------ state
    @property
    def running(self) -> bool:
        return bool(self.queue)

    @property
    def active(self) -> bool:
        return self.running or bool(self.results) or bool(self.problem)

    def result(self, page: dict) -> PageResult | None:
        return self.results.get(page_key(page))

    def words(self) -> list[dict]:
        return [w for r in self.results.values() for w in r.words]

    def doubts(self, pages: list[dict]) -> list[tuple[int, int]]:
        """(page, word) of everything that should be looked at, in reading order."""
        return [
            (n, i)
            for n, page in enumerate(pages)
            if (r := self.result(page))
            for i, w in enumerate(r.words)
            if level(w) != "good"
        ]

    def found(self, pages: list[dict]) -> list[list]:
        """What to store: ``[[page, words], ...]``."""
        return [
            [n, r.words] for n, page in enumerate(pages) if (r := self.result(page)) and r.words
        ]

    # ------------------------------------------------------------ work
    def start(self, pages: list[dict]) -> None:
        waiting = {page_key(p) for p in self.queue if "clip" not in p}
        self._add([p for p in pages if page_key(p) not in waiting])

    def _add(self, new: list[dict]) -> None:
        idle = not self.running
        if idle:
            self.total, self.problem = 0, ""
        self.queue += new
        self.total += len(new)
        if idle and new:
            self._next()
        self.changed.emit()

    def start_area(self, page: dict, clip: list[float]) -> None:
        """Recognise a part of a page, in addition to what is already known about it."""
        self._add([{**page, "clip": clip}])

    def cancel(self) -> None:
        """Stop; what has been recognised so far stays."""
        if self.queue:
            self._worker.cancel(self)
            self._recogniser().cancel(self)
            self.queue.clear()
            self.changed.emit()

    def clear(self) -> None:
        self.cancel()
        self.results.clear()
        self.problem = ""
        self.changed.emit()

    def forget(self, pages: list[dict]) -> None:
        """Drop what no longer fits the pages there are now."""
        known = {page_key(p) for p in pages}
        if any(key not in known for key in self.results):
            self.results = {k: r for k, r in self.results.items() if k in known}
            self.changed.emit()

    def _next(self) -> None:
        if not self.queue:
            return
        page = self.queue[0]
        self._worker.request(
            "ocr_image",
            {"session": self._session, "id": page["id"], "clip": page.get("clip")},
            lambda info, data: self._recognise(page, info, data),
            lambda _code, message: self._done(page, PageResult(page_key(page), problem=message)),
            priority=7,
            group=self,
            timeout_ms=60_000,
        )

    def _recognise(self, page: dict, info: dict, data) -> None:
        if pictures := info.get("pictures"):
            self._parts(page, info["kind"], pictures, [])
            return
        if "w" not in info:
            self._done(page, PageResult(page_key(page), kind=info["kind"]))
            return

        def answered(words: list[dict], turn: int) -> None:
            if clip := page.get("clip"):
                old = self.result(page)
                words = _joined(old.words if old else [], words, clip)
                turn = 0
            self._done(page, PageResult(page_key(page), words, info["kind"], turn))

        self._read(page, info, data, answered)

    def _parts(self, page: dict, kind: str, pictures: list, words: list[dict]) -> None:
        """Recognise the pictures of a page one after the other."""
        if not pictures:
            self._done(page, PageResult(page_key(page), words, kind))
            return
        clip = pictures[0]
        self._worker.request(
            "ocr_image",
            {"session": self._session, "id": page["id"], "clip": clip},
            lambda info, data: self._read(
                page, info, data,
                lambda found, _turn: self._parts(
                    page, kind, pictures[1:], _joined(words, found, clip)
                ),
            ),
            lambda _code, message: self._done(page, PageResult(page_key(page), problem=message)),
            priority=7,
            group=self,
            timeout_ms=60_000,
        )  # fmt: skip

    def _read(self, page: dict, info: dict, data, use: Callable[[list[dict], int], None]) -> None:
        """Hand a picture to the recogniser; its words come back in points of the page."""

        def answered(found: dict, _payload) -> None:
            for word in found["words"]:
                word["q"] = [
                    [info["x"] + x * info["sx"], info["y"] + y * info["sy"]] for x, y in word["q"]
                ]
            use(without_native(found["words"], info["native"]), found["turn"])

        def failed(code: str, message: str) -> None:
            if code == "ocr_missing":
                self.problem = message
                self.queue.clear()
                self.changed.emit()
            else:
                self._done(page, PageResult(page_key(page), problem=message))

        self._recogniser().request(
            "recognise",
            {k: info[k] for k in ("w", "h", "stride")},
            answered,
            failed,
            group=self,
            timeout_ms=PAGE_TIMEOUT_MS,
            payload=data,
        )

    def _done(self, page: dict, result: PageResult) -> None:
        self.results[result.key] = result
        if self.queue and self.queue[0] is page:
            self.queue.pop(0)
        self._next()
        self.changed.emit()
