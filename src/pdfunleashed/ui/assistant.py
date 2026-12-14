"""Questions about the document, and a summary of it (ADR-0013), in the side panel.

A small language model writes the answers on this computer. It sees only passages of the document,
numbered; it is told to answer from them alone and to name the number after each statement. The
numbers become links to the places on the page, so that every answer can be checked. Answers are
shown, never acted on: nothing in the document is changed.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, Qt, QUrl
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .components import IconButton, label
from .icons import icon

if TYPE_CHECKING:
    from pdfunleashed.infrastructure.worker.client import WorkerClient

    from .canvas import PageCanvas
    from .local_ai import LocalAi, MeaningSearch

PASSAGES = 5  # passages an answer is written from
SUMMARY_PAGES = 30  # a summary reads the first pages only
PART = 3500  # characters of the document the model reads for one part of a summary
NOT_THERE = "Das steht nicht im Dokument."


def tr(text: str) -> str:
    return QCoreApplication.translate("Assistant", text)


def _rules() -> str:
    """The instructions for answers. German for the model; it answers in the question's language."""
    return (
        "Du beantwortest Fragen zu einem Dokument. Antworte nur mit dem, was in den Auszügen steht, "
        "kurz und in der Sprache der Frage. Gib nach jeder Aussage die Nummer des Auszugs in eckigen "
        "Klammern an, z. B. [2]. Steht die Antwort nicht in den Auszügen, sage genau: "
        f"«{NOT_THERE}» Schreibe nie ß, sondern ss."
    )


SUMMARY = (
    "Du fasst Dokumente sachlich zusammen, ohne etwas hinzuzufügen oder zu bewerten, in der Sprache "
    "des Dokuments. Gib nach jedem Punkt die Seite an, z. B. (S. 3). Schreibe nie ß, sondern ss."
)
_CITED = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")
_PAGE = re.compile(r"\((?:S\.|Seite|p\.|pag\.)\s*(\d+)(?:\s*[-–]\s*(\d+))?\)")


class AssistantPanel(QWidget):
    """The side panel tab: an offer to load the model, or the conversation."""

    def __init__(self):
        super().__init__()
        self._ai: LocalAi | None = None
        self._run: Callable[[], None] | None = None
        self.entries: list[dict] = []  # {"question", "answer", "sources", "busy", "note"}
        box = QVBoxLayout(self)
        box.setContentsMargins(theme.SPACE_S, theme.SPACE_S, theme.SPACE_S, theme.SPACE_S)
        box.setSpacing(theme.SPACE_S)

        self.offer = QWidget()
        column = QVBoxLayout(self.offer)
        column.setContentsMargins(theme.SPACE_S, theme.SPACE_S, theme.SPACE_S, theme.SPACE_S)
        column.setSpacing(theme.SPACE_M)
        what = label(tr("Fragen Sie etwas zum Dokument, oder lassen Sie es zusammenfassen. Jede "
                        "Antwort zeigt die Stellen, auf die sie sich stützt."))  # fmt: skip
        what.setWordWrap(True)
        self.load = QPushButton(tr("Laden …"))
        self.load.setToolTip(
            tr("Lädt das KI-Modell, das danach ohne Internet auf diesem Computer läuft.")
        )
        column.addWidget(what)
        column.addWidget(self.load, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch()

        self.chat = QWidget()
        inner = QVBoxLayout(self.chat)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(theme.SPACE_S)
        top = QHBoxLayout()
        self.summary = QToolButton(text=tr("Zusammenfassen"))
        self.summary.setProperty("role", "text")
        self.clear = QToolButton(text=tr("Leeren"))
        self.clear.setProperty("role", "text")
        self.clear.clicked.connect(self.forget)
        top.addWidget(self.summary)
        top.addStretch()
        top.addWidget(self.clear)
        inner.addLayout(top)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.document().setIndentWidth(theme.SPACE_M)  # the panel is narrow
        self.view.setAccessibleName(tr("Antworten"))
        self.view.setPlaceholderText(tr("Zum Beispiel: «Wie lange ist die Kündigungsfrist?»"))
        inner.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE_XS)
        self.field = QLineEdit()
        self.field.setPlaceholderText(tr("Frage zum Dokument"))
        self.field.setAccessibleName(tr("Frage zum Dokument"))
        self.field.setClearButtonEnabled(True)
        self.send = IconButton(icon_=icon("send"), label=tr("Fragen"))
        self.stop = IconButton(icon_=icon("square"), label=tr("Anhalten"))
        self.stop.hide()
        row.addWidget(self.field, 1)
        row.addWidget(self.send)
        row.addWidget(self.stop)
        inner.addLayout(row)
        note = label(tr("Die KI kann sich irren. Prüfen Sie die genannten Stellen."), "secondary")
        note.setWordWrap(True)
        inner.addWidget(note)

        box.addWidget(self.offer, 1)
        box.addWidget(self.chat, 1)
        self.chat.hide()

    # ------------------------------------------------------------ showing
    def show_ready(self, ready: bool) -> None:
        self.offer.setVisible(not ready)
        self.chat.setVisible(ready)

    def set_busy(self, busy: bool) -> None:
        self.send.setVisible(not busy)
        self.stop.setVisible(busy)
        self.summary.setEnabled(not busy)
        self.clear.setEnabled(not busy)

    def forget(self) -> None:
        self.entries.clear()
        self.render()

    def render(self) -> None:
        parts = []
        for n, e in enumerate(self.entries):
            parts.append(f"<p><b>{html.escape(e['question'])}</b></p>")
            body = _linked(e["answer"], n, e.get("sources", []), e.get("pages", 0))
            if e.get("busy") and not e["answer"]:
                body = f"<i>{html.escape(e.get('status', ''))}</i>"
            parts.append(f"<div>{body}</div>")
            if note := e.get("note"):
                parts.append(f"<p><i>{html.escape(note)}</i></p>")
            if (used := e.get("used")) and not e.get("busy"):
                links = " · ".join(
                    f'<a href="src:{n}:{i}">{_page_name(page)}</a>' for i, page in used
                )
                parts.append(f"<p>{html.escape(tr('Quellen:'))} {links}</p>")
            parts.append("<hr>")
        self.view.setHtml("".join(parts))
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())


def _page_name(page: int) -> str:
    return html.escape(tr("S. {0}").format(page + 1)).replace(" ", "&nbsp;")


def _linked(text: str, entry: int, sources: list, pages: int) -> str:
    """The answer as HTML: paragraphs and lists, «[2]» and «(S. 3)» as links to the places."""
    out, items = [], []
    for line in html.escape(text).splitlines():
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)

        def cited(m: re.Match) -> str:
            numbers = [int(x) for x in re.split(r"\s*,\s*", m[1])]
            if not all(1 <= x <= len(sources) for x in numbers):
                return ""  # a passage the model was not given: no link, no claim
            return " ".join(
                f'<a href="src:{entry}:{x - 1}">{_page_name(sources[x - 1][0])}</a>'
                for x in numbers
            )

        def page(m: re.Match) -> str:
            n = int(m[1])
            shown = m[0][1:-1].replace(" ", "&nbsp;")
            return f'(<a href="page:{n - 1}">{shown}</a>)' if 1 <= n <= pages else m[0]

        line = _PAGE.sub(page, _CITED.sub(cited, line))
        bullet = re.match(r"\s*(?:[-*•]|\d+\.)\s+(.*)", line)
        if bullet:
            items.append(f"<li>{bullet[1]}</li>")
            continue
        if items:
            out.append("<ul>" + "".join(items) + "</ul>")
            items = []
        if line.strip():
            out.append(f"<p>{line}</p>")
    if items:
        out.append("<ul>" + "".join(items) + "</ul>")
    return "".join(out)


class Assistant:
    """One document's conversation: finds the passages, has the answer written, shows it."""

    def __init__(
        self, panel: AssistantPanel, ai: LocalAi, worker: WorkerClient, session: str,
        canvas: PageCanvas, meanings: MeaningSearch, pages: Callable[[], list[dict]],
    ):  # fmt: skip
        self.panel, self._ai, self._worker = panel, ai, worker
        self._session, self._canvas, self._meanings, self._pages = session, canvas, meanings, pages
        self._entry: dict | None = None
        panel.load.clicked.connect(self._load)
        panel.send.clicked.connect(self.ask)
        panel.field.returnPressed.connect(self.ask)
        panel.stop.clicked.connect(self.halt)
        panel.summary.clicked.connect(self.summarise)
        panel.view.anchorClicked.connect(self._go)
        self.refresh()

    @property
    def _group(self) -> str:
        return f"assistant:{self._session}"

    def refresh(self) -> None:
        self.panel.show_ready(self._ready())

    def _ready(self) -> bool:
        from .local_ai import needed

        return all(m.installed for m in needed(self._ai.model("assistant")))

    def _load(self) -> None:
        if self._ai.offer("assistant"):
            self.refresh()
            self.panel.field.setFocus()

    # ------------------------------------------------------------ asking
    def ask(self) -> None:
        question = self.panel.field.text().strip()
        if not question or self._entry is not None:
            return
        if not self._ready():
            self._load()
            if not self._ready():
                return
        self.panel.field.clear()
        entry = self._begin(question, tr("Sucht passende Stellen …"))

        def found(hits: list) -> None:
            if entry is not self._entry:
                return
            entry["sources"] = [(page, rects) for page, rects, _t, _s in hits]
            if not hits:
                self._end(entry, tr("Das steht nicht im Dokument."))
                return
            excerpts = "\n\n".join(
                f"[{n + 1}] ({tr('S. {0}').format(page + 1)}) {text}"
                for n, (page, _r, text, _s) in enumerate(hits)
            )
            entry["status"] = tr("Schreibt …")
            self.panel.render()
            self._write(entry, _rules(), f"Auszüge:\n\n{excerpts}\n\nFrage: {question}", 300,
                        lambda text: self._answered(entry, text))  # fmt: skip

        def moved(read: int, of: int) -> None:
            if of and entry is self._entry:
                entry["status"] = tr("Liest das Dokument … {0} %").format(round(100 * read / of))
                self.panel.render()

        self._meanings.search(question, self._pages(), moved, found, lambda m: self._fail(entry, m),
                              top=PASSAGES, close=0.3, least=0.25)  # fmt: skip

    def _answered(self, entry: dict, text: str) -> None:
        numbers = {int(x) for m in _CITED.finditer(text) for x in re.split(r"\s*,\s*", m[1])}
        used = sorted(x - 1 for x in numbers if 1 <= x <= len(entry["sources"]))
        entry["used"] = [(i, entry["sources"][i][0]) for i in used]
        if not used and NOT_THERE not in text:
            entry["note"] = tr("Ohne Angabe der Stelle. Bitte im Dokument prüfen.")
            entry["used"] = [(i, page) for i, (page, _r) in enumerate(entry["sources"])]
        self._end(entry, text)

    # ------------------------------------------------------------ summary
    def summarise(self) -> None:
        if self._entry is not None:
            return
        if not self._ready():
            self._load()
            if not self._ready():
                return
        count = min(SUMMARY_PAGES, len(self._pages()))
        entry = self._begin(tr("Zusammenfassung"), tr("Liest das Dokument …"))
        entry["pages"] = len(self._pages())
        if len(self._pages()) > count:
            entry["note"] = tr("Zusammengefasst sind die ersten {0} Seiten.").format(count)

        def read(found: list) -> None:
            if entry is not self._entry:
                return
            parts, part = [], ""
            for page, passages in found:
                for text, _rects in passages:
                    piece = f"(S. {page + 1}) {text}\n"
                    if part and len(part) + len(piece) > PART:
                        parts.append(part)
                        part = ""
                    part += piece
            if part:
                parts.append(part)
            if not parts:
                self._end(
                    entry,
                    tr(
                        "Das Dokument enthält keinen Text. Bei einem Scan zuerst den Text erkennen."
                    ),
                )
                return
            if len(parts) == 1:
                self._final(entry, parts[0])
                return
            notes: list[str] = []

            def next_part() -> None:
                n = len(notes)
                if n == len(parts):
                    self._final(entry, "\n".join(notes))
                    return
                entry["status"] = tr("Liest Teil {0} von {1} …").format(n + 1, len(parts))
                self.panel.render()
                self._write(entry, SUMMARY, "Halte die wichtigsten Punkte dieses Teils in höchstens "
                            "drei Stichpunkten fest:\n\n" + parts[n], 160,
                            lambda text: (notes.append(text), next_part()), quiet=True)  # fmt: skip

            next_part()

        self._worker.request("passages", {"session": self._session, "pages": list(range(count))},
                             lambda found, _p: read(found), lambda _c, m: self._fail(entry, m),
                             priority=6, group=self._group)  # fmt: skip

    def _final(self, entry: dict, text: str) -> None:
        entry["status"] = tr("Schreibt …")
        self.panel.render()
        self._write(entry, SUMMARY, "Fasse dieses Dokument in höchstens sechs Stichpunkten "
                    "zusammen:\n\n" + text, 400, lambda answer: self._end(entry, answer))  # fmt: skip

    # ------------------------------------------------------------ writing
    def _begin(self, question: str, status: str) -> dict:
        entry = {"question": question, "answer": "", "busy": True, "status": status}
        self._entry = entry
        self.panel.entries.append(entry)
        self.panel.set_busy(True)
        self.panel.render()
        return entry

    def _write(self, entry: dict, system: str, user: str, most: int,
               done: Callable[[str], None], *, quiet: bool = False) -> None:  # fmt: skip
        folder = str(self._ai.model("assistant").folder)

        def piece(text) -> None:
            if entry is self._entry and not quiet:
                entry["answer"] += str(text)
                self.panel.render()

        def written(result: dict, _payload) -> None:
            if entry is self._entry:
                done(result["text"])

        self._ai.client().request(
            "write", {"folder": folder, "system": system, "user": user, "most": most},
            written, lambda _c, m, *_r: self._fail(entry, m), group=self._group, progress=piece,
        )  # fmt: skip

    def _end(self, entry: dict, text: str) -> None:
        entry["answer"], entry["busy"] = text, False
        self._entry = None
        self.panel.set_busy(False)
        self.panel.render()

    def _fail(self, entry: dict, message: str) -> None:
        if entry is self._entry:
            entry["note"] = message
            self._end(entry, entry["answer"])

    def halt(self) -> None:
        entry = self._entry
        if entry is None:
            return
        self._meanings.stop()
        self._worker.cancel(self._group)
        if self._ai._client:
            self._ai._client.interrupt(self._group)
        entry["note"] = tr("Angehalten.")
        self._end(entry, entry["answer"])

    def close(self) -> None:
        if self._entry is not None:
            self.halt()

    # ------------------------------------------------------------ sources
    def _go(self, url: QUrl) -> None:
        kind, _, rest = url.toString().partition(":")
        if kind == "page":
            self._canvas.go_to_page(int(rest))
        elif kind == "src":
            n, i = (int(x) for x in rest.split(":"))
            page, rects = self.panel.entries[n]["sources"][i]
            self._canvas.set_hits({page: [rects]}, (page, 0))
            self._canvas.show_area(page, rects[0])
