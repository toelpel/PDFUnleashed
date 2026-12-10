"""Setting a document anew: the original beside the new pages, and what got lost on the way."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from . import theme
from .components import label
from .dialogs import _Form
from .previews import PageView, PreviewPane

if TYPE_CHECKING:
    from .document_view import DocumentView

TIMEOUT_MS = 600_000
WIDTH = 270


def tr(text: str) -> str:
    return QCoreApplication.translate("Rebuild", text)


class _NewView(PageView):
    """A page of the new document; nothing until there is one."""

    ready = False

    def set_pages(self, pages: list[dict]) -> None:
        self._pages, self.ready = pages, True
        self.page = min(self.page, len(pages) - 1)
        self._pixmap = None
        self.refresh()

    def set_error(self, message: str) -> None:
        self.release()
        self.ready, self._pixmap, self._error = False, None, message
        self.update()

    def _request(self) -> None:
        if not self.ready:
            return
        self._worker.cancel(self._group)
        scale = max(0.05, self.page_rect().width() * self.devicePixelRatioF() / self.page_size()[0])

        def shown(info: dict, data) -> None:
            img = QImage(data, info["w"], info["h"], info["stride"], QImage.Format.Format_RGB888)
            self._pixmap = QPixmap.fromImage(img)
            self.update()

        args = {"session": self._session, "page": self.page, "scale": scale}
        self._worker.request("rebuild_look", args, shown, lambda *_: None, priority=2,
                             group=self._group)  # fmt: skip


class RebuildDialog(_Form):
    def __init__(self, view: DocumentView):
        self._view = view
        pages = view.model.pages
        self.old = PageView(view._worker, view.session, pages, 0)
        self.new = _NewView(view._worker, view.session, pages, 0)
        self.new.setAccessibleName(tr("Vorschau des neuen Dokuments"))
        self.old_pane = PreviewPane(self.old, list(range(len(pages))))
        self.new_pane = PreviewPane(self.new, [0])
        both = QWidget()
        row = QHBoxLayout(both)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACE_M)
        for title, pane in ((tr("Original"), self.old_pane), (tr("Neu"), self.new_pane)):
            column = QVBoxLayout()
            head = label(title, "secondary")
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(head)
            column.addWidget(pane, 1)
            row.addLayout(column, 1)
        super().__init__(
            view.window(), tr("Dokument neu aufbauen"), tr("Neues PDF speichern …"), both
        )
        self.resize(1120, 640)

        intro = label(tr(
            "Text, Tabellen und Bilder werden in ein neues PDF gesetzt, in einer Spalte und mit "
            "anderer Schrift. Das Original bleibt, wie es ist."
        ))  # fmt: skip
        intro.setWordWrap(True)
        intro.setFixedWidth(WIDTH)
        self.form.addRow(intro)
        self.scale = QComboBox()
        for key, text in (
            ("same", tr("Wie im Original")), ("larger", tr("Grösser")), ("large", tr("Sehr gross")),
        ):  # fmt: skip
            self.scale.addItem(text, key)
        self.row(tr("Schriftgrösse:"), self.scale)
        self.size_ = QComboBox()
        self.size_.addItem(tr("Wie im Original"), "same")
        self.size_.addItem(tr("A4"), "a4")
        self.row(tr("Seitenformat:"), self.size_)
        self.pages = QCheckBox(tr("Seitenwechsel beibehalten"))
        self.furniture = QCheckBox(tr("Kopf- und Fusszeilen im Text behalten"))
        for box in (self.pages, self.furniture):
            self.form.addRow(box)
            box.toggled.connect(self._ask)
        for combo in (self.scale, self.size_):
            combo.currentIndexChanged.connect(self._ask)
        self.notes = label("", "secondary")
        self.notes.setWordWrap(True)
        self.notes.setFixedWidth(WIDTH)
        self.notes.setContentsMargins(0, theme.SPACE_M, 0, 0)
        self.form.addRow(self.notes)
        self.result_: dict | None = None
        self.finished.connect(self._release)
        self._ask()

    def options(self) -> dict:
        return {
            "scale": self.scale.currentData(), "size": self.size_.currentData(),
            "pages": self.pages.isChecked(), "furniture": self.furniture.isChecked(),
        }  # fmt: skip

    def _ask(self, *_args) -> None:
        worker = self._view._worker
        worker.cancel(self)
        self.result_ = None
        self.ok.setEnabled(False)
        self.error.hide()
        self.notes.setText(tr("Wird aufgebaut …"))

        def done(result: dict, _payload) -> None:
            self.result_ = result
            self.new.set_pages(result["pages"])
            self.new_pane.set_pages(list(range(len(result["pages"]))))
            self.notes.setText("\n\n".join(self._report(result)))
            if self._view.state["encrypted"]:
                self.notes.setText(
                    self.notes.text() + "\n\n" + tr("Das neue PDF hat kein Passwort.")
                )
            self.ok.setEnabled(True)

        def failed(_code: str, message: str) -> None:
            self.notes.setText("")
            self.new.set_error("")
            self.error.setText(message)
            self.error.show()

        worker.request(
            "rebuild", {"session": self._view.session, "options": self.options()}, done, failed,
            priority=2, group=self, timeout_ms=TIMEOUT_MS,
        )  # fmt: skip

    @staticmethod
    def _report(r: dict) -> list[str]:
        now, out = len(r["pages"]), []
        out.append(
            tr("{0} Seiten statt {1}.").format(now, r["was"])
            if now != 1 else tr("1 Seite statt {0}.").format(r["was"])
        )  # fmt: skip
        if r["lost"]:
            out.append(
                tr("Achtung: {0} Zeichen fehlen. Bitte genau vergleichen.").format(r["lost"])
            )
        else:
            out.append(tr("Alle Zeichen des Textes sind enthalten. Reihenfolge bitte prüfen."))
        if r["repeated"]:
            out.append(tr("Weggelassen: wiederholte Kopf- und Fusszeilen."))
        if r["drawings"]:
            out.append(tr("Weggelassen: Linien und Hintergründe ({0}).").format(r["drawings"]))
        if r["scans"]:
            out.append(
                tr("Seiten ohne erkannten Text, als Bild übernommen: {0}.").format(r["scans"])
            )
        return out

    def _release(self) -> None:
        self._view._worker.cancel(self)
        self.old.release()
        self.new.release()
