"""Longer work in the worker, one step after the other, with a progress display."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QProgressDialog, QWidget

from pdfunleashed.infrastructure.worker.client import WorkerClient

Job = tuple[str, dict]
STEP_TIMEOUT_MS = 600_000


class JobRun(QObject):
    """Runs ``jobs``; afterwards ``done(results)`` or ``failed(code, message)``.

    ``step`` sees every answer as it arrives. Cancelling simply ends the run.
    """

    def __init__(
        self,
        parent: QWidget,
        worker: WorkerClient,
        title: str,
        jobs: list[Job],
        done: Callable[[list], None],
        failed: Callable[[str, str], None],
        step: Callable[[int, dict, memoryview], None] | None = None,
        cancelled: Callable[[], None] | None = None,
    ):
        super().__init__(parent)
        self._worker, self._jobs = worker, jobs
        self._done, self._failed, self._step = done, failed, step
        self._cancelled = cancelled
        self._results: list = []
        self._over = False
        self.dialog = QProgressDialog(title, self.tr("Abbrechen"), 0, len(jobs), parent)
        self.dialog.setWindowTitle(title)
        self.dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.dialog.setMinimumDuration(400)
        self.dialog.setAutoClose(False)
        self.dialog.setAutoReset(False)
        self.dialog.canceled.connect(self._cancel)
        worker.restarted.connect(self._restarted)
        self._next()

    def _next(self) -> None:
        if self._over:
            return
        at = len(self._results)
        self.dialog.setValue(at)
        if at == len(self._jobs):
            self._end()
            self._done(self._results)
            return
        op, args = self._jobs[at]
        self._worker.request(
            op, args, self._answer, self._wrong, priority=2, group=self, timeout_ms=STEP_TIMEOUT_MS
        )

    def _answer(self, result, payload) -> None:
        if self._over:
            return
        if self._step:
            self._step(len(self._results), result, payload)
        self._results.append(result)
        self._next()

    def _wrong(self, code: str, message: str) -> None:
        if not self._over:
            self._end()
            self._failed(code, message)

    def _restarted(self) -> None:
        self._wrong("worker", self.tr("Die PDF-Verarbeitung wurde unterbrochen."))

    def _cancel(self) -> None:
        if not self._over:
            self._worker.cancel(self)
            self._end()
            if self._cancelled:
                self._cancelled()

    def _end(self) -> None:
        self._over = True
        self._worker.restarted.disconnect(self._restarted)
        self.dialog.canceled.disconnect(self._cancel)
        self.dialog.close()
        self.dialog.deleteLater()
        self.deleteLater()
