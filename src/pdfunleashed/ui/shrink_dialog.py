"""Making a file smaller: the three ways side by side, with their sizes and a preview."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QRadioButton

from .components import label
from .dialogs import _Form
from .previews import PageView, PreviewPane

if TYPE_CHECKING:
    from .document_view import DocumentView

LEVELS = ("exact", "good", "small")
TIMEOUT_MS = 600_000


def tr(text: str) -> str:
    return QCoreApplication.translate("Shrink", text)


def size_text(size: int) -> str:
    """As Windows shows it, in Swiss notation."""
    if size >= 2**20:
        return f"{size / 2**20:.1f} MB"
    return f"{max(1, round(size / 1024))} kB"


class _SmallView(PageView):
    """A page of the smaller file; without a level, of the document itself."""

    level = ""

    def set_level(self, level: str) -> None:
        if level != self.level:
            self.level = level
            self.refresh()

    def _request(self) -> None:
        if not self.level:
            super()._request()
            return
        self._worker.cancel(self._group)
        scale = max(0.05, self.page_rect().width() * self.devicePixelRatioF() / self.page_size()[0])

        def ready(info: dict, data) -> None:
            img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
            self._pixmap = QPixmap.fromImage(img)
            self.update()

        args = {"session": self._session, "page": self.page, "scale": scale, "level": self.level}
        self._worker.request(
            "optimise_look", args, ready, lambda *_: None, priority=2, group=self._group
        )


class ShrinkDialog(_Form):
    """``level``: the chosen way."""

    def __init__(self, view: DocumentView):
        pages = view.model.pages
        self.picture = _SmallView(view._worker, view.session, pages, view.canvas.current_page)
        self.pane = PreviewPane(self.picture, list(range(len(pages))))
        super().__init__(
            view.window(), tr("Datei verkleinern"), tr("Kleinere Kopie speichern …"), self.pane
        )
        self.resize(900, 620)
        self._view, self._results, self._problems = view, {}, {}
        self.now = label("")
        self.form.addRow(self.now)
        self._group = QButtonGroup(self)
        self.choices: dict[str, QRadioButton] = {}
        self._notes = {}
        for level, title, text in (
            ("exact", tr("Ohne Verlust"), tr("Sieht genau gleich aus.")),
            ("good", tr("Gut"), tr("Bilder mit rund 200 dpi. Gut zum Drucken.")),
            ("small", tr("Klein"), tr("Bilder mit rund 120 dpi. Für Bildschirm und E-Mail.")),
        ):
            button = QRadioButton(title)
            button.setAccessibleDescription(text)
            self._group.addButton(button)
            button.toggled.connect(self._sync)
            self.choices[level] = button
            note = label("", "secondary")
            note.setWordWrap(True)
            note.setFixedWidth(260)
            note.setContentsMargins(26, 0, 0, 8)
            self._notes[level] = (note, text)
            self.form.addRow(button)
            self.form.addRow(note)
        self.original = QCheckBox(tr("Original zeigen"))
        self.original.toggled.connect(self._sync)
        self.form.addRow(self.original)
        self.choices["good"].setChecked(True)
        self._moved = False
        self.pane.page_changed.connect(lambda _n: setattr(self, "_moved", True))
        self.finished.connect(self._release)
        self._ask(0)

    @property
    def level(self) -> str:
        return next(k for k, b in self.choices.items() if b.isChecked())

    def result_text(self) -> tuple[str, str]:
        r = self._results[self.level]
        return size_text(r["before"]), size_text(r["after"])

    def _ask(self, at: int) -> None:
        if at == len(LEVELS):
            return
        level = LEVELS[at]

        def done(result: dict, _payload) -> None:
            self._results[level] = result
            if result["pictures"] and not self._moved:  # where a difference is most likely
                self.pane.show_page(result["pictures"][0])
            self._sync()
            self._ask(at + 1)

        def failed(_code: str, message: str) -> None:
            self._problems[level] = message
            self._sync()
            self._ask(at + 1)

        self._view._worker.request(
            "optimise", {"session": self._view.session, "level": level}, done, failed,
            priority=2, group=self, timeout_ms=TIMEOUT_MS,
        )  # fmt: skip

    def _sync(self, *_args) -> None:
        if len(self._notes) < len(LEVELS) or not hasattr(self, "original"):
            return  # still being built
        for level, (note, text) in self._notes.items():
            if r := self._results.get(level):
                self.now.setText(tr("Jetzt: {0}").format(size_text(r["before"])))
                share = round(100 * (1 - r["after"] / r["before"]))
                if share >= 1:
                    size = tr("{0} ({1} % kleiner)").format(size_text(r["after"]), share)
                else:
                    size = tr("Wird nicht kleiner.")
            else:
                size = self._problems.get(level) or tr("Wird berechnet …")
            note.setText(f"{size}\n{text}")
        chosen = self._results.get(self.level)
        self.ok.setEnabled(bool(chosen and chosen["after"] < chosen["before"]))
        shown = "" if self.original.isChecked() or not chosen else self.level
        self.picture.set_level(shown)

    def _release(self) -> None:
        self._view._worker.cancel(self)
        self.picture.release()
