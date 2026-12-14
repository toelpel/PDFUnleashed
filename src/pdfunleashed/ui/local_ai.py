"""The local AI features (ADR-0012): loading a model when it is first wanted, and using it.

A model is loaded only after the person has seen what it is, how big and from where, and chosen to
load it. Afterwards everything runs on this computer; documents never leave it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QCoreApplication, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pdfunleashed.infrastructure.ai import models
from pdfunleashed.infrastructure.worker.client import WorkerClient

from . import theme
from .components import label

if TYPE_CHECKING:
    from .document_view import DocumentView
    from .main_window import MainWindow

PAGES_AT_ONCE = 10
KINDS = ["person", "organisation", "address", "birth"]


def tr(text: str) -> str:
    return QCoreApplication.translate("LocalAi", text)


def _mb(size: int) -> str:
    if size >= 1e9:
        return tr("{0} GB").format(f"{size / 1e9:.1f}")
    return tr("{0} MB").format(round(size / 1e6))


def _fit(dialog: QDialog) -> None:
    """Exactly as tall as the wrapped lines need at the present width: Qt guesses the height
    for a narrower window and leaves gaps."""
    dialog.layout().activate()
    dialog.resize(dialog.width(), dialog.layout().totalHeightForWidth(dialog.width()))


def titles() -> dict[str, tuple[str, str]]:
    return {
        "meaning": (
            tr("Suche nach Bedeutung"),
            tr("Findet Stellen, die dasselbe meinen, auch mit anderen Worten oder in einer "
               "anderen Sprache."),
        ),
        "assistant": (
            tr("Fragen zum Dokument"),
            tr("Beantwortet Fragen zum Dokument und fasst es zusammen. Jede Antwort zeigt die "
               "Stellen, auf die sie sich stützt."),
        ),
        "personal": (
            tr("Namen, Firmen und Adressen finden"),
            tr("Findet Personen, Firmen, Adressen und Geburtsdaten, auch ohne festes Muster, "
               "zum Schwärzen und vor dem Weitergeben."),
        ),
    }  # fmt: skip


class _Loader(QObject):
    """Loads one model in a thread; the signals arrive in the UI thread."""

    moved = Signal(int, int)
    ended = Signal(str)  # "" when done, else why not

    def __init__(self, wanted: list[models.Model]):
        super().__init__()
        self.wanted, self.stop = wanted, False

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            total, before = sum(m.size for m in self.wanted), 0
            for model in self.wanted:
                models.install(model, lambda done, _t, b=before: self.moved.emit(b + done, total),
                               lambda: self.stop)  # fmt: skip
                before += model.size
        except models.Stopped:
            self.ended.emit("stopped")
        except OSError, PermissionError:
            self.ended.emit("failed")
        else:
            self.ended.emit("")


def needed(model: models.Model) -> list[models.Model]:
    """The model, after those it works with (search by meaning finds the passages to answer
    from), as far as they are not loaded."""
    others = [models.Model(n, model.folder.with_name(n)) for n in model.spec.get("needs", ())]
    return [m for m in [*others, model] if not m.installed] or [model]


class ModelDialog(QDialog):
    """What a model is for, how big it is and where it comes from; loads it on request."""

    def __init__(self, parent: QWidget, model: models.Model):
        super().__init__(parent)
        self.model = model
        self.wanted = needed(model)  # the model, and those it works with that are not here yet
        title, text = titles()[model.name]
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_M)
        what = label(text)
        what.setWordWrap(True)
        box.addWidget(what)
        how = label(
            tr("Dafür braucht es ein KI-Modell von {0}. Es wird einmal geladen und läuft danach "
               "ohne Internet auf diesem Computer. Ihre Dokumente verlassen ihn nie.").format(
                _mb(sum(m.size for m in self.wanted))
            ),
        )  # fmt: skip
        how.setWordWrap(True)
        box.addWidget(how)
        source = label("\n".join(
            tr("Modell {0}, Lizenz {1}, von huggingface.co").format(
                m.spec["model"], m.spec["license"]) for m in self.wanted
        ), "secondary")  # fmt: skip
        source.setWordWrap(True)
        box.addWidget(source)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.status = label("", "secondary")
        self.status.hide()
        box.addWidget(self.bar)
        box.addWidget(self.status)
        buttons = QDialogButtonBox()
        self.load = buttons.addButton(tr("Laden"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.load.setDefault(True)
        self.cancel = buttons.addButton(tr("Abbrechen"), QDialogButtonBox.ButtonRole.RejectRole)
        self.load.clicked.connect(self._start)
        self.cancel.clicked.connect(self.reject)
        box.addWidget(buttons)
        self._loader: _Loader | None = None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _fit(self)

    def _start(self) -> None:
        self.load.setEnabled(False)
        self.bar.show()
        self.status.show()
        self.status.setText(tr("Wird geladen …"))
        _fit(self)
        self._loader = _Loader(self.wanted)
        self._loader.moved.connect(self._moved)
        self._loader.ended.connect(self._ended)
        self._loader.start()

    def _moved(self, done: int, total: int) -> None:
        self.bar.setValue(int(1000 * done / max(1, total)))
        self.status.setText(tr("{0} von {1}").format(_mb(done), _mb(total)))

    def _ended(self, why: str) -> None:
        self._loader = None
        if not why:
            self.accept()
            return
        self.load.setEnabled(True)
        self.load.setText(tr("Nochmals versuchen"))
        self.bar.hide()
        self.status.setProperty("role", "error")
        self.status.style().polish(self.status)
        self.status.setText(
            tr("Abgebrochen.") if why == "stopped"
            else tr("Das Laden hat nicht geklappt. Ist der Computer mit dem Internet verbunden?")
        )  # fmt: skip
        self.status.setWordWrap(True)
        _fit(self)

    def reject(self) -> None:
        if self._loader:
            self._loader.stop = True  # the thread ends and tidies up; nothing half done stays
        super().reject()


class ModelsDialog(QDialog):
    """Datei › KI-Funktionen: what is loaded, to load or remove."""

    def __init__(self, parent: QWidget, data: Path,
                 find: Callable[[str], models.Model] | None = None):  # fmt: skip
        super().__init__(parent)
        self._find = find or (lambda name: models.model(data, name))
        self.setWindowTitle(tr("KI-Funktionen"))
        self.setMinimumWidth(520)
        self._data = data
        box = QVBoxLayout(self)
        box.setContentsMargins(*[theme.SPACE_L] * 4)
        box.setSpacing(theme.SPACE_L)
        intro = label(tr("Die KI läuft auf diesem Computer, ohne Internet. Jede Funktion braucht "
                         "ein Modell, das einmal geladen wird."), "secondary")  # fmt: skip
        intro.setWordWrap(True)
        box.addWidget(intro)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(theme.SPACE_L)
        self.grid.setVerticalSpacing(theme.SPACE_M)
        box.addLayout(self.grid)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("Schliessen"))
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)
        self.buttons: dict[str, QPushButton] = {}
        self._fill()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _fit(self)

    def _fill(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for row, name in enumerate(models.NAMES):
            model = self._find(name)
            title, text = titles()[name]
            column = QVBoxLayout()
            column.setSpacing(2)
            column.setContentsMargins(0, 0, 0, 0)
            head = label(title)
            bold = head.font()
            bold.setBold(True)
            head.setFont(bold)
            what = label(text, "secondary")
            what.setWordWrap(True)
            shared = model.installed and not model.folder.is_relative_to(self._data)
            state = (tr("Für alle Benutzer bereitgestellt, {0}") if shared
                     else tr("Geladen, {0}") if model.installed else tr("Nicht geladen, {0}"))  # fmt: skip
            column.addWidget(head)
            column.addWidget(what)
            column.addWidget(label(state.format(_mb(model.size)), "secondary"))
            holder = QWidget()
            holder.setLayout(column)
            self.grid.addWidget(holder, row, 0)
            button = QPushButton(tr("Entfernen") if model.installed else tr("Laden …"))
            button.setAutoDefault(False)
            button.clicked.connect(lambda _c=False, m=model: self._toggle(m))
            self.buttons[name] = button
            button.setVisible(not shared)  # only the administrator can remove it
            self.grid.addWidget(button, row, 1, Qt.AlignmentFlag.AlignTop)
        self.grid.setColumnStretch(0, 1)

    def _toggle(self, model: models.Model) -> None:
        if model.installed:
            models.remove(model)
        else:
            ModelDialog(self, model).exec()
        self._fill()
        _fit(self)


class LocalAi(QObject):
    """The window's way to the models: asks to load them, runs them in their own process."""

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self._w = window
        self._client: WorkerClient | None = None

    @property
    def data(self) -> Path:
        return self._w._settings.folder

    @property
    def allowed(self) -> bool:
        """An administrator can switch the local AI off when installing (``/noai``)."""
        from pdfunleashed.infrastructure import setup

        return setup.policy().get("ai", True) is not False

    def model(self, name: str) -> models.Model:
        """The user's own copy, or one an administrator put into the program folder."""
        own = models.model(self.data, name)
        if not own.installed:
            from pdfunleashed.infrastructure import setup

            if (root := setup.portable_root()) and (shared := models.model(root, name)).installed:
                return shared
        return own

    def client(self) -> WorkerClient:
        """Its own process, started when it is first needed."""
        if self._client is None:
            from pdfunleashed.infrastructure.ai import server

            self._client = WorkerClient(self, target=server.run, timeout_ms=600_000)
        return self._client

    def shutdown(self) -> None:
        if self._client:
            self._client.shutdown()

    def offer(self, name: str) -> bool:
        """Whether the model is here, after offering to load it."""
        target = self.model(name)
        if all(m.installed for m in needed(target)):
            return True
        return ModelDialog(self._w, target).exec() == QDialog.DialogCode.Accepted

    def overview(self) -> None:
        ModelsDialog(self._w, self.data, self.model).exec()

    # ------------------------------------------------------------ names
    def names(
        self, view: DocumentView, done: Callable[[list], None], *, pages: int | None = None,
        counts: dict[str, int] | None = None, failed: Callable[[], None] | None = None,
    ) -> None:  # fmt: skip
        """Find persons, companies, addresses and birth dates on every page, or on the first
        ``pages``; places as the PDF worker gives them for :meth:`Protection._mark_found`.
        ``counts`` gets how many of each kind were found; ``failed()`` follows an error shown."""
        count = len(view.model.pages) if pages is None else min(pages, len(view.model.pages))
        progress = QProgressDialog(tr("Namen und Adressen werden gesucht …"), tr("Abbrechen"),
                                   0, count, self._w)  # fmt: skip
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(400)
        folder = str(self.model("personal").folder)
        found: list = []
        state = {"next": 0, "seen": 0}

        def wrong(code: str, message: str, *_rest) -> None:
            progress.close()
            self._w.message.show_message("error", message)
            if failed:
                failed()

        def ask_words() -> None:
            if progress.wasCanceled():
                return
            start = state["next"]
            if start >= count:
                finish()
                return
            pages = list(range(start, min(count, start + PAGES_AT_ONCE)))
            state["next"] = pages[-1] + 1
            self._w._worker.request("page_words", {"session": view.session, "pages": pages},
                                    lambda result, _p: read(result), wrong)  # fmt: skip

        def read(pages: list[dict]) -> None:
            todo = [p for p in pages if p["words"]]
            state["seen"] += len(pages) - len(todo)
            if not todo:
                progress.setValue(state["seen"])
                ask_words()
                return
            left = {"n": len(todo)}
            for page in todo:

                def got(spans: list, _payload, page=page) -> None:
                    for span in spans:
                        if counts is not None:
                            counts[span["kind"]] = counts.get(span["kind"], 0) + 1
                    if spans:
                        found.append([page["page"], [
                            [page["spans"][s["first"]][0], page["spans"][s["last"]][1]]
                            for s in spans
                        ]])  # fmt: skip
                    state["seen"] += 1
                    progress.setValue(state["seen"])
                    left["n"] -= 1
                    if not left["n"]:
                        ask_words()

                self.client().request(
                    "names", {"folder": folder, "words": page["words"], "kinds": KINDS},
                    got, wrong, group=f"names:{view.session}",
                )  # fmt: skip

        def finish() -> None:
            progress.setValue(count)
            if not found:
                done([])
                return
            found.sort()
            self._w._worker.request("spans_found", {"session": view.session, "found": found},
                                    lambda places, _p: done(places), wrong)  # fmt: skip

        progress.canceled.connect(lambda: self.client().cancel(f"names:{view.session}"))
        ask_words()


TOP = 8  # hits at most
CLOSE = 0.1  # how far below the best hit others may lie
LEAST = 0.46  # below this nothing is meant, however good it is among the rest


class MeaningSearch(QObject):
    """Search by meaning in one document: compares the question with every passage.

    The passages are read once and kept with their vectors per page and page revision, so that
    the next question takes a moment only. Hits come best first.
    """

    PAGES = 6  # pages read in one go

    def __init__(self, ai: LocalAi, worker: WorkerClient, session: str):
        super().__init__(ai)
        self._ai, self._worker, self._session = ai, worker, session
        self._known: dict[tuple, tuple[list, np.ndarray]] = {}  # page key -> passages, vectors
        self._run = 0

    @property
    def _group(self) -> str:
        return f"meaning:{self._session}"

    @staticmethod
    def _key(page: dict) -> tuple:
        return page["id"], page.get("rev", 0), page.get("rotation", 0)

    def stop(self) -> None:
        self._run += 1
        self._worker.cancel(self._group)
        if self._ai._client:
            self._ai._client.cancel(self._group)

    def search(
        self, query: str, pages: list[dict], moved: Callable[[int, int], None],
        done: Callable[[list], None], failed: Callable[[str], None], *, top: int = TOP,
        close: float = CLOSE, least: float = LEAST,
    ) -> None:  # fmt: skip
        """``done([(page, rects, text, score), ...])``, best first; ``moved(read, of)``.
        At most ``top`` hits, within ``close`` of the best and not below ``least``."""
        self.stop()
        run = self._run
        folder = str(self._ai.model("meaning").folder)
        keys = [self._key(p) for p in pages]
        self._known = {k: v for k, v in self._known.items() if k in set(keys)}
        missing = [n for n, k in enumerate(keys) if k not in self._known]
        total = len(missing)

        def wrong(_code: str, message: str, *_rest) -> None:
            if run == self._run:
                failed(message)

        def read_on() -> None:
            if run != self._run:
                return
            moved(total - len(missing), total)
            if not missing:
                ask()
                return
            chunk = missing[: self.PAGES]
            del missing[: self.PAGES]
            self._worker.request("passages", {"session": self._session, "pages": chunk},
                                 lambda found, _p: weigh(found), wrong,
                                 priority=6, group=self._group)  # fmt: skip

        def weigh(found: list) -> None:
            texts = [text for _n, parts in found for text, _r in parts]
            if not texts:
                keep(found, np.zeros((0, 1), np.float32))
                return
            self._ai.client().request(
                "meanings", {"folder": folder, "texts": texts},
                lambda info, data: keep(found, _vectors(info, data)), wrong, group=self._group,
            )  # fmt: skip

        def keep(found: list, vectors: np.ndarray) -> None:
            if run != self._run:
                return
            at = 0
            for n, parts in found:
                self._known[keys[n]] = (parts, vectors[at : at + len(parts)])
                at += len(parts)
            read_on()

        def ask() -> None:
            self._ai.client().request(
                "meanings", {"folder": folder, "texts": [query]},
                lambda info, data: rank(_vectors(info, data)[0]), wrong, group=self._group,
            )  # fmt: skip

        def rank(question: np.ndarray) -> None:
            if run != self._run:
                return
            scored = []
            for n, key in enumerate(keys):
                parts, vectors = self._known[key]
                if len(parts):
                    for i, score in enumerate(vectors @ question):
                        scored.append((float(score), n, i))
            scored.sort(reverse=True)
            best = scored[0][0] if scored else 0.0
            hits = []
            for score, n, i in scored[:top]:
                if score < max(least, best - close):
                    break
                text, rects = self._known[keys[n]][0][i]
                hits.append((n, rects, text, score))
            done(hits)

        read_on()


def _vectors(info: dict, data: bytes) -> np.ndarray:
    return np.frombuffer(data, "<f4").reshape(info["count"], info["width"])
