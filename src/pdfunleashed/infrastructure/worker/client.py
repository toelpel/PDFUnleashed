"""UI-side handle on the PDF worker. Never blocks the UI thread.

Requests are queued here and sent one at a time, so a stale render is cancelled simply by
dropping it. If the worker dies or exceeds its time limit it is restarted, and ``restarted`` tells
the open documents to reload.
"""

from __future__ import annotations

import contextlib
import heapq
import itertools
import multiprocessing as mp
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from multiprocessing.connection import wait
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal, Slot

from . import server
from .protocol import ProtocolError, decode, encode

TIMEOUT_MS = 20_000
# A page that reliably kills the worker must not cause an endless restart loop.
MAX_RESTARTS, RESTART_WINDOW_S = 3, 60

Callback = Callable[[dict | list | None, memoryview], None]
ErrorCallback = Callable[[str, str], None]


def worker_text(text: str) -> str:
    """Texts of the PDF worker are German; they are translated where they are shown."""
    return QCoreApplication.translate("Worker", text) if text else text


@dataclass(order=True)
class _Job:
    priority: int
    seq: int
    op: str = field(compare=False)
    args: dict = field(compare=False)
    done: Callback = field(compare=False)
    failed: ErrorCallback | None = field(compare=False)
    group: object = field(compare=False)
    timeout_ms: int | None = field(compare=False)
    payload: bytes | memoryview = field(default=b"", compare=False)
    progress: Callable[[Any], None] | None = field(default=None, compare=False)
    cancelled: bool = field(default=False, compare=False)
    tag: object = field(default=None, compare=False)


def _send(conn, data: bytes) -> None:
    with contextlib.suppress(OSError, ValueError):  # the reader thread reports the disconnect
        conn.send_bytes(data)


class WorkerClient(QObject):
    restarted = Signal()
    gave_up = Signal()
    _received = Signal(int, object)  # generation, bytes | None on disconnect

    def __init__(self, parent: QObject | None = None, timeout_ms: int = TIMEOUT_MS,
                 target: Callable = server.run):  # fmt: skip
        super().__init__(parent)
        self._target = target
        self._queue: list[_Job] = []
        self._seq = itertools.count(1)
        self._current: _Job | None = None
        self._generation = 0
        self._closing = False
        self._stopped = False
        self._restarts: list[float] = []
        self._received.connect(self._on_received)
        self._watchdog = QTimer(self, singleShot=True)
        self._timeout_ms = timeout_ms
        self._watchdog.timeout.connect(self._on_timeout)
        self._start()

    # -------------------------------------------------------------- API
    def request(self, op: str, args: dict, done: Callback, failed: ErrorCallback | None = None,
                *, priority: int = 5, group: object = None,
                timeout_ms: int | None = None, payload: bytes | memoryview = b"",
                progress: Callable[[Any], None] | None = None, tag: object = None) -> None:  # fmt: skip
        job = _Job(priority, next(self._seq), op, args, done, failed, group, timeout_ms, payload,
                   progress=progress, tag=tag)  # fmt: skip
        heapq.heappush(self._queue, job)
        self._pump()

    def cancel(self, group: object) -> None:
        """Drop queued jobs of a group; the answer to a running one is discarded."""
        self._queue = [j for j in self._queue if j.group != group]
        heapq.heapify(self._queue)
        if self._current and self._current.group == group:
            self._current.cancelled = True

    def interrupt(self, group: object) -> None:
        """Drop the jobs of a group, and ask the one running to end early, for a worker that
        listens while it works (the AI process does); its answer is discarded."""
        self.cancel(group)
        if self._current and self._current.group == group and self._conn is not None:
            self._current.cancelled = True
            with contextlib.suppress(OSError):
                self._conn.send_bytes(encode({"op": "stop"}))

    def cancel_except(self, group: object, wanted: set) -> set:
        """Drop the queued jobs of a group whose tag is not wanted any more; return their tags.

        Jobs without a tag, and the one running, stay.
        """
        dropped = {j.tag for j in self._queue
                   if j.group == group and j.tag is not None and j.tag not in wanted}  # fmt: skip
        if dropped:
            self._queue = [j for j in self._queue if j.group != group or j.tag not in dropped]
            heapq.heapify(self._queue)
        return dropped

    @property
    def pid(self) -> int | None:
        return self._process.pid

    def shutdown(self) -> None:
        self._closing = True
        self._watchdog.stop()
        self._queue.clear()
        self._conn.close()
        self._process.join(0.5)
        if self._process.is_alive():
            self._process.terminate()
            self._process.join(1)

    # -------------------------------------------------------------- process
    def _start(self) -> None:
        self._generation += 1
        ctx = mp.get_context("spawn")
        self._conn, child = ctx.Pipe()
        self._process = ctx.Process(target=self._target, args=(child,), daemon=True)
        self._process.start()
        child.close()
        threading.Thread(
            target=self._read,
            args=(self._conn, self._process.sentinel, self._generation),
            daemon=True,
        ).start()

    def _read(self, conn, sentinel: int, generation: int) -> None:
        while True:
            try:
                # The pipe alone is not enough: a worker killed while starting leaves its end
                # open in this process, and no EOF would ever arrive.
                data = conn.recv_bytes() if conn in wait([conn, sentinel]) else None
            except EOFError, OSError:
                data = None
            try:
                self._received.emit(generation, data)
            except RuntimeError:  # the QObject is already gone during shutdown
                return
            if data is None:
                return

    def _pump(self) -> None:
        if self._current or not self._queue or self._closing or self._stopped:
            return
        job = self._current = heapq.heappop(self._queue)
        try:
            header = {"id": job.seq, "op": job.op, "args": job.args}
            if job.payload:  # large: sending blocks until the other side reads
                data, conn = encode(header, job.payload), self._conn
                threading.Thread(target=_send, args=(conn, data), daemon=True).start()
            else:
                self._conn.send_bytes(encode(header))
        except OSError:
            return  # the reader thread reports the disconnect
        self._watchdog.start(job.timeout_ms or self._timeout_ms)

    @Slot(int, object)
    def _on_received(self, generation: int, data: bytes | None) -> None:
        if generation != self._generation or self._closing or self._stopped:
            return
        if data is None:
            self._restart()
            return
        try:
            header, payload = decode(data)
        except ProtocolError:
            self._restart()
            return
        job = self._current
        if job is None or header.get("id") != job.seq:
            return
        if "progress" in header:
            self._watchdog.start(job.timeout_ms or self._timeout_ms)
            if job.progress and not job.cancelled:
                job.progress(header["progress"])
            return
        self._current = None
        self._watchdog.stop()
        self._pump()  # keep the worker busy while the UI handles this result
        if job.cancelled:
            return
        if header["ok"]:
            job.done(header.get("result"), payload)
        elif job.failed:
            job.failed(header["code"], worker_text(header["message"]))

    def _on_timeout(self) -> None:
        self._restart()

    def _restart(self) -> None:
        self._watchdog.stop()
        job, self._current = self._current, None
        now = time.monotonic()
        self._restarts = [t for t in self._restarts if now - t < RESTART_WINDOW_S] + [now]
        self._process.kill()
        self._conn.close()
        self._queue.clear()
        if len(self._restarts) > MAX_RESTARTS:
            self._generation += 1  # ignore whatever the dead worker still delivers
            self._stopped = True
            self.gave_up.emit()
            return
        self._start()
        if job and job.failed and not job.cancelled:
            job.failed(
                "worker_crashed", worker_text("Die PDF-Verarbeitung wurde unerwartet beendet.")
            )
        self.restarted.emit()
