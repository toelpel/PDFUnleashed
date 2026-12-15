"""The tab «Schützen»: blacking out, passwords, document properties."""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QDateTime, QLocale, QObject, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QWidget,
)

from pdfunleashed.domain.sensitive import KINDS

from .accessibility_dialog import AccessibilityDialog, picture_of
from .archive_dialog import ArchiveDialog
from .components import label
from .dialogs import _Form
from .digital_sign_dialog import DigitalSignDialog
from .share_check_dialog import ShareCheckDialog

if TYPE_CHECKING:
    from .document_view import DocumentView
    from .main_window import MainWindow

_PDF_FILTER = "PDF-Dateien (*.pdf)"
KEYS = "signing"  # beside the settings: the certificate for signing and its protected key
MAX_WORDS = 40
SHARE_CHECK_AI_PAGES = 30  # names are looked for by the AI on the first pages only
ROLE = Qt.ItemDataRole.UserRole


def tr(text: str) -> str:
    return QCoreApplication.translate("Protect", text)


def _note(text: str, role: str = "secondary") -> QLabel:
    out = label(text, role)
    out.setWordWrap(True)
    return out


def _password_field(dialog: _Form, text: str) -> QLineEdit:
    field = dialog.row(text, QLineEdit())
    field.setEchoMode(QLineEdit.EchoMode.Password)
    return field


class FindDialog(_Form):
    """What to look for and mark: a text, or personal data by its pattern."""

    def __init__(self, parent: QWidget, ai: bool = True):
        super().__init__(parent, tr("Suchen und markieren"), tr("Markieren"))
        self.setMinimumWidth(420)
        self.field = self.row(tr("Text:"), QLineEdit())
        self.words = QCheckBox(tr("Nur ganze Wörter"))
        self.form.addRow("", self.words)
        self.kinds: dict[str, QCheckBox] = {}
        names = (tr("E-Mail-Adressen"), tr("Telefonnummern"), tr("IBAN"), tr("AHV-Nummern"),
                 tr("Kreditkarten"))  # fmt: skip
        for n, (kind, text) in enumerate(zip(KINDS, names, strict=True)):
            self.kinds[kind] = QCheckBox(text)
            self.form.addRow(tr("Angaben:") if n == 0 else "", self.kinds[kind])
            self.kinds[kind].toggled.connect(self._sync)
        self.names = QCheckBox(tr("Namen, Firmen und Adressen (KI)"))
        self.names.setToolTip(tr("Findet sie mit einem KI-Modell, das auf diesem Computer läuft."))
        if ai:  # an administrator may have switched the local AI off
            self.form.addRow("", self.names)
        else:
            self.names.hide()
        self.names.toggled.connect(self._sync)
        self.form.addRow(
            _note(
                tr(
                    "Alles wird zuerst nur markiert. Bitte prüfen: "
                    "Die Suche kann Stellen übersehen."
                )
            )
        )
        self.field.textChanged.connect(self._sync)
        self._sync()

    def chosen(self) -> list[str]:
        return [k for k, box in self.kinds.items() if box.isChecked()]

    def _sync(self, *_args) -> None:
        self.ok.setEnabled(
            bool(self.field.text().strip() or self.chosen() or self.names.isChecked())
        )


def _hidden_places() -> dict[str, str]:
    """Where a hidden word was found, as the redaction gate names it."""
    return {
        "link_address": tr("in der Adresse eines Links"),
        "link_target": tr("im Ziel eines Links"),
        "bookmark": tr("in einem Lesezeichen"),
        "field": tr("in einem Formularfeld"),
        "comment": tr("in einem Kommentar"),
        "part": tr("in einem eingebetteten Teil einer Seite"),
        "page": tr("im Inhalt einer Seite"),
        "page_label": tr("in der Seitennummerierung"),
        "font": tr("in einer Schrift"),
        "data": tr("in den Daten der Datei"),
    }


class RedactDialog(_Form):
    """The last look before blacking out."""

    def __init__(self, parent: QWidget, found: dict):
        super().__init__(parent, tr("Schwärzen"), tr("Geschwärzte Kopie erstellen …"))
        self.setMinimumWidth(480)
        self.more: list[str] = []  # words to mark first
        places, pages = sum(n for _, n in found["marks"]), len(found["marks"])
        text = tr("1 Stelle wird") if places == 1 else tr("{0} Stellen werden").format(places)
        where = tr("auf 1 Seite") if pages == 1 else tr("auf {0} Seiten").format(pages)
        self.form.addRow(label(tr("{0} {1} endgültig entfernt.").format(text, where)))
        rest = [
            t
            for on, t in (
                (found["metadata"], tr("Titel, Autor und andere Angaben zum Dokument")),
                (found["comments"], tr("Kommentare")),
                (found["fields"], tr("Formularfelder (die Eingaben bleiben sichtbar)")),
                (found["attachments"], tr("Angehängte Dateien")),
                (found["signed"], tr("Die digitale Signatur")),
            )
            if on
        ]
        if rest:
            self.form.addRow(_note("\n• ".join([tr("Auch entfernt werden:"), *rest])))
        self.list = QListWidget()
        words = sorted(found["elsewhere"].items(), key=lambda w: (w[1], w[0]))[:MAX_WORDS]
        if words:
            self.form.addRow(
                _note(
                    tr(
                        "Diese Wörter stehen auch an Stellen, die nicht markiert sind. Auch entfernen?"
                    )
                )
            )
            for word, count in words:
                item = QListWidgetItem(f"{word} ({count})")
                item.setData(ROLE, word)
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.list.addItem(item)
            self.list.setObjectName("doubts")
            self.list.setAccessibleName(tr("Wörter, die noch vorkommen"))
            self.list.setFixedHeight(12 + 34 * min(4, len(words)))
            self.list.itemChanged.connect(lambda _i: self._sync())
            self.form.addRow(self.list)
        self.form.addRow(
            _note(
                tr(
                    "Das Original behält seinen ganzen Inhalt. Geben Sie nur die neue Datei weiter "
                    "und prüfen Sie sie vorher."
                )
            )
        )
        if found["problem"]:
            self.show_error(found["problem"])
            self.ok.setEnabled(False)

    def _sync(self) -> None:
        items = [self.list.item(i) for i in range(self.list.count())]
        self.more = [i.data(ROLE) for i in items if i.checkState() == Qt.CheckState.Checked]
        create = tr("Geschwärzte Kopie erstellen …")
        self.ok.setText(tr("Auch markieren") if self.more else create)


class PasswordDialog(_Form):
    """``values()``: the password to open, and what is allowed without the other one."""

    RIGHTS = ("print", "copy", "change")

    def __init__(self, parent: QWidget):
        super().__init__(parent, tr("Mit Passwort schützen"), tr("Geschützte Kopie erstellen …"))
        self.setMinimumWidth(440)
        self.first = _password_field(self, tr("Passwort zum Öffnen:"))
        self.second = _password_field(self, tr("Wiederholen:"))
        self.reveal = QCheckBox(tr("Passwort anzeigen"))
        self.reveal.toggled.connect(self._reveal)
        self.form.addRow("", self.reveal)
        self.allow = self.row(tr("Erlauben:"), QComboBox())
        for text, rights in (
            (tr("Alles"), self.RIGHTS),
            (tr("Lesen, drucken und kopieren"), ("print", "copy")),
            (tr("Lesen und drucken"), ("print",)),
            (tr("Nur lesen"), ()),
        ):
            self.allow.addItem(text, list(rights))
        self.owner = _password_field(self, tr("Besitzerpasswort:"))
        self.form.addRow(
            _note(
                tr(
                    "Ohne Passwort lässt sich die Datei nicht mehr öffnen. "
                    "Niemand kann es wiederherstellen."
                )
            )
        )
        for field in (self.first, self.second, self.owner):
            field.textChanged.connect(self._sync)
        self.allow.currentIndexChanged.connect(self._sync)
        self._sync()

    @property
    def _limited(self) -> bool:
        return len(self.allow.currentData()) < len(self.RIGHTS)

    def _reveal(self, on: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
        for field in (self.first, self.second, self.owner):
            field.setEchoMode(mode)

    def _sync(self, *_args) -> None:
        self.form.setRowVisible(self.owner, self._limited)
        ready = self.first.text() and self.second.text()
        self.ok.setEnabled(bool(ready and (not self._limited or self.owner.text())))
        self.error.hide()

    def accept(self) -> None:
        if self.first.text() != self.second.text():
            self.show_error(tr("Die Passwörter stimmen nicht überein."))
        elif len(self.first.text()) < 6:
            self.show_error(tr("Das Passwort braucht mindestens 6 Zeichen."))
        elif self._limited and self.owner.text() == self.first.text():
            self.show_error(tr("Das Besitzerpasswort muss ein anderes sein."))
        else:
            super().accept()

    def values(self) -> dict:
        return {
            "user": self.first.text(),
            "owner": self.owner.text() if self._limited else "",
            "rights": list(self.allow.currentData()),
        }


class PropertiesDialog(_Form):
    FIELDS = ("title", "author", "subject", "keywords")

    def __init__(self, parent: QWidget, found: dict, editable: bool):
        super().__init__(parent, tr("Dokumenteigenschaften"), tr("Übernehmen"))
        self.setMinimumWidth(520)
        self.fields: dict[str, QLineEdit] = {}
        self._before = {k: found[k] for k in self.FIELDS}
        names = (tr("Titel:"), tr("Autor:"), tr("Thema:"), tr("Stichwörter:"))
        for key, text in zip(self.FIELDS, names, strict=True):
            self.fields[key] = self.row(text, QLineEdit(found[key]))
            self.fields[key].setReadOnly(not editable)
            self.fields[key].textChanged.connect(self._sync)
        clear = QPushButton(tr("Alle leeren"))
        clear.clicked.connect(lambda: [f.clear() for f in self.fields.values()])
        self.form.addRow("", clear)
        clear.setVisible(editable)
        for text, value in found["facts"]:
            shown = QLabel(value, wordWrap=True)
            shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.form.addRow(text + ":", shown)
        self._sync()

    def values(self) -> dict:
        return {k: f.text().strip() for k, f in self.fields.items()}

    def _sync(self, *_args) -> None:
        self.ok.setEnabled(self.values() != {k: v.strip() for k, v in self._before.items()})


def _merged(first: list, second: list) -> list:
    """Places of two searches, by page; a place found twice counts once."""
    pages: dict[int, list] = {}
    for n, hits in (*first, *second):
        have = pages.setdefault(n, [])
        have.extend(h for h in hits if h not in have)
    return sorted([n, hits] for n, hits in pages.items())


class Protection(QObject):
    """Runs the commands of the tab for a window."""

    def __init__(self, window: MainWindow):
        super().__init__(window)
        self._w = window
        self._signing: tuple[DocumentView, dict] | None = None  # waiting for the place of the note

    def _request(self, view: DocumentView, op: str, args: dict, use) -> None:
        self._w._worker.request(
            op, {"session": view.session, **args}, lambda found, _: use(found), self._w._job_failed
        )

    def _copy_of(self, view: DocumentView, suffix: str) -> Path | None:
        name = view.path.with_name(f"{view.path.stem} {suffix}.pdf")
        return self._w._target(tr("Neue Datei speichern"), name, _PDF_FILTER)

    # ------------------------------------------------------------ blacking out
    def mark(self, view: DocumentView) -> None:
        """Mark the selected text, or start marking with the mouse."""
        areas = view.canvas.selected_areas()
        self._w._pick_tool("redact")
        if areas:
            view.change("mark", pages=[[n, [list(r) for r in rects]] for n, rects in areas])

    def find(self, view: DocumentView) -> None:
        dialog = FindDialog(self._w, self._w.ai.allowed)
        if not self._w._ask(dialog):
            return
        args = {
            "query": dialog.field.text(), "kinds": dialog.chosen(), "case": False,
            "words": dialog.words.isChecked(),
        }  # fmt: skip
        names = dialog.names.isChecked()
        if names and not self._w.ai.model("personal").installed:
            names = self._w.ai.offer("personal")
            if not names and not (args["query"].strip() or args["kinds"]):
                return
        self._w._pick_tool("redact")

        def found(places: list) -> None:
            if names:
                self._w.ai.names(view, lambda more: self._mark_found(view, _merged(places, more)))
            else:
                self._mark_found(view, places)

        if args["query"].strip() or args["kinds"]:
            self._request(view, "sensitive", args, found)
        else:
            found([])

    def _mark_found(self, view: DocumentView, found: list, then=None) -> None:
        pages = [[n, [r for rects, _ in hits for r in rects]] for n, hits in found]
        count = sum(len(hits) for _, hits in found)
        if not count:
            self._w.message.show_message("info", tr("Nichts gefunden."))
            return

        def done(_result: dict) -> None:
            if then:
                then()
                return
            view.show_page(pages[0][0])
            text = tr("1 Stelle markiert.")
            if count > 1:
                text = tr("{0} Stellen markiert.").format(count)
            self._w.message.show_message(
                "info", text + " " + tr("Entfernt wird erst mit «Schwärzen»."),
                (tr("Rückgängig"), lambda: view.change("undo")),
            )  # fmt: skip

        view.change("mark", pages=pages, then=done)

    def apply(self, view: DocumentView) -> None:
        def look(found: dict) -> None:
            if not found["marks"]:
                self._w._pick_tool("redact")
                self._w.message.show_message(
                    "info", tr("Markieren Sie zuerst mit der Maus, was entfernt werden soll.")
                )
                return
            dialog = RedactDialog(self._w, found)
            if not self._w._ask(dialog):
                return
            if dialog.more:
                self._mark_words(view, dialog.more)
            elif path := self._copy_of(view, tr("geschwärzt")):
                self._redact(view, path, [])

        self._request(view, "redaction", {}, look)

    def _redact(self, view: DocumentView, path: Path, keep: list[str]) -> None:
        """``keep``: words the user chose to leave where they are hidden."""
        args = {"session": view.session, "path": str(path), "keep": keep}

        def done(results: list) -> None:
            report = results[0]
            if word := report.get("hidden"):
                self._hidden(view, path, keep, word, report["where"])
            else:
                self._redacted(path, report, keep)

        self._w._run_jobs(tr("Wird geschwärzt …"), [("redact", args)], done)

    def _hidden(self, view: DocumentView, path: Path, keep: list, word: str, where: str) -> None:
        """A marked word still stands where nobody sees it: nothing was written."""
        places = _hidden_places()
        text = tr(
            "Nicht gespeichert: «{0}» steht noch unsichtbar {1}. Diese Stelle lässt sich nicht "
            "sicher entfernen. Ist das Wort harmlos, können Sie es dort lassen."
        ).format(word, places.get(where, places["data"]))
        self._w.message.show_message(
            "warning", text,
            (tr("«{0}» behalten und speichern").format(word),
             lambda: self._redact(view, path, [*keep, word])),
        )  # fmt: skip

    def _mark_words(self, view: DocumentView, words: list[str]) -> None:
        """Mark these too, then show the question again."""
        word, *rest = words

        def then() -> None:
            if rest:
                self._mark_words(view, rest)
            else:
                self.apply(view)

        args = {"query": word, "kinds": [], "case": False, "words": True}
        self._request(view, "sensitive", args, lambda found: self._mark_found(view, found, then))

    def remind(self) -> None:
        """A document was saved while something is marked."""
        self._w.message.show_message(
            "warning",
            tr("Gespeichert. Die markierten Stellen sind noch lesbar, bis Sie sie schwärzen."),
            (tr("Schwärzen …"), self._w.actions_["redact_apply"].trigger),
        )

    def _redacted(self, path: Path, report: dict, keep: list[str]) -> None:
        self._w.open_path(path)
        text = tr("Geschwärzt und geprüft: {0}").format(path.name)
        if links := report.get("links"):
            gone = tr("1 Link enthielt ein geschwärztes Wort und wurde entfernt.")
            if links > 1:
                gone = tr("{0} Links enthielten ein geschwärztes Wort und wurden entfernt.")
            text += ". " + gone.format(links)
        if keep:
            words = ", ".join(f"«{w}»" for w in keep)
            text += ". " + tr("Wie gewählt steht noch unsichtbar in der Datei: {0}").format(words)
        if report["changed"]:
            pages = ", ".join(str(n + 1) for n in report["changed"][:10])
            more = tr("Auf Seite {0} ist mehr verschwunden als markiert. Bitte prüfen.")
            text += ". " + more.format(pages)
        kind = "warning" if report["changed"] or keep else "success"
        self._w.message.show_message(kind, text)

    # ------------------------------------------------------------ passing it on
    def share_check(self, view: DocumentView) -> None:
        """Show what could go along by mistake; offer a cleaned copy."""

        def look(found: dict) -> None:
            a = self._w.actions_
            actions = {
                "redact_apply": a["redact_apply"].trigger,
                "redact_find": a["redact_find"].trigger,
            }
            ai = self._w.ai
            if ai.allowed and ai.model("personal").installed and "names" not in found:
                counts: dict[str, int] = {}

                def named(_places: list) -> None:
                    personal = {**found["personal"], **counts}
                    look({**found, "personal": personal, "names": True})

                self._w.ai.names(view, named, pages=SHARE_CHECK_AI_PAGES, counts=counts,
                                 failed=lambda: look({**found, "names": False}))  # fmt: skip
                return
            dialog = ShareCheckDialog(self._w, found, actions)
            if not self._w._ask(dialog) or not dialog.chosen:
                return
            if path := self._copy_of(view, tr("bereinigt")):
                args = {"session": view.session, "path": str(path), "chosen": dialog.chosen}
                self._w._run_jobs(
                    tr("Wird bereinigt …"), [("clean_copy", args)], lambda _r: self._cleaned(path)
                )

        self._request(view, "share_check", {}, look)

    # ------------------------------------------------------------ accessibility
    def accessibility(self, view: DocumentView) -> None:
        """Show what keeps screen readers from the document; put right what can be."""

        def render(page: int, rect: list[float], size: tuple[int, int], show) -> None:
            dpr = self._w.devicePixelRatioF()
            width, height = rect[2] - rect[0], rect[3] - rect[1]
            scale = min(size[0] / max(width, 1), size[1] / max(height, 1), 3) * dpr
            clip = [round(v * scale) for v in rect]
            args = {"session": view.session, "page": page, "scale": scale, "clip": clip,
                    "once": True}  # fmt: skip
            self._w._worker.request(
                "render", args, lambda info, data: show(picture_of(info, data, dpr)),
                lambda *_: None, priority=2,
            )  # fmt: skip

        def look(found: dict) -> None:
            a = self._w.actions_
            actions = {k: a[k].trigger for k in ("ocr_all", "form_fields", "protect")}
            dialog = AccessibilityDialog(self._w, found, actions, render,
                                         editable=not view.state["blocked"])  # fmt: skip
            if not self._w._ask(dialog) or not (wanted := dialog.wanted()):
                return
            view.change("accessible", wanted=wanted,
                        then=lambda _r: self._w.message.show_message(
                            "success", tr("Barrierefreiheit verbessert. Rückgängig ist möglich; "
                                          "zum Behalten speichern.")))  # fmt: skip

        self._request(view, "accessibility", {}, look)

    # ------------------------------------------------------------ archiving
    def archive(self, view: DocumentView) -> None:
        """Show what a PDF/A copy changes or what stands in its way; save and open it."""

        def look(found: dict) -> None:
            actions = {"unprotect": self._w.actions_["unprotect"].trigger}
            if not self._w._ask(ArchiveDialog(self._w, found, actions)):
                return
            if path := self._copy_of(view, "PDF-A"):
                args = {"session": view.session, "path": str(path)}
                self._w._run_jobs(tr("Wird als PDF/A gespeichert …"), [("archive_copy", args)],
                                  lambda _r: self._archived(path))  # fmt: skip

        self._request(view, "archive", {}, look)

    def _archived(self, path: Path) -> None:
        self._w.open_path(path)
        self._w.message.show_message(
            "success", tr("PDF/A-Kopie gespeichert und geprüft: {0}").format(path.name)
        )

    def _cleaned(self, path: Path) -> None:
        self._w.open_path(path)
        self._w.message.show_message(
            "success", tr("Bereinigte Kopie gespeichert und geprüft: {0}").format(path.name)
        )

    # ------------------------------------------------------------ signing
    def sign_digital(self, view: DocumentView) -> None:
        """Ask who signs, then where the note goes, then where the signed copy is saved."""
        self._signing = None
        if view.state["encrypted"]:
            self._w.message.show_message(
                "error", tr("PDFs mit Passwort können noch nicht unterschrieben werden.")
            )
            return
        if view.state["dirty"]:
            sure = QMessageBox.question(
                self._w, tr("Digital unterschreiben"),
                tr("Unterschrieben wird die gespeicherte Fassung. Jetzt speichern?"),
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
            )  # fmt: skip
            if sure == QMessageBox.StandardButton.Save:
                self._w.save(view, then=lambda: self.sign_digital(view))
            return
        dialog = DigitalSignDialog(self._w, self._w._settings.folder / KEYS, self._w._settings)
        if not self._w._ask(dialog):
            return
        values = {**dialog.values(), "signer": dialog.info["name"]}
        if values["visible"]:
            self._signing = (view, values)
            self._w._pick_tool("seal")
        else:
            self._sign(view, values, 0, None)

    @property
    def waiting(self) -> bool:
        """Whether a signature waits for the place of its note."""
        return self._signing is not None

    def sealed(self, view: DocumentView, page: int, box: list) -> None:
        """The place of the note was chosen."""
        if self._signing and self._signing[0] is view:
            values, self._signing = self._signing[1], None
            self._sign(view, values, page, box)

    def _sign(self, view: DocumentView, values: dict, page: int, box: list | None) -> None:
        path = self._copy_of(view, tr("unterschrieben"))
        if not path:
            return
        now = datetime.datetime.now().astimezone().replace(microsecond=0)
        shown = QLocale().toString(QDateTime.currentDateTime(), QLocale.FormatType.ShortFormat)
        lines = [values["signer"], tr("Digital unterschrieben"), shown]
        if values["reason"]:
            lines.append(tr("Grund: {0}").format(values["reason"]))
        options = {
            "page": page, "rect": box, "lines": lines, "signer": values["signer"],
            "reason": values["reason"], "place": values["place"], "when": now.isoformat(),
        }  # fmt: skip
        args = {"session": view.session, "path": str(path),
                "keys": str(self._w._settings.folder / KEYS), "options": options}  # fmt: skip
        self._w._run_jobs(tr("Wird unterschrieben …"), [("sign", args)],
                          lambda _r: self._signed(path))  # fmt: skip

    def _signed(self, path: Path) -> None:
        self._w.open_path(path)
        self._w.message.show_message(
            "success", tr("Unterschrieben und geprüft: {0}").format(path.name)
        )

    # ------------------------------------------------------------ password
    def set_password(self, view: DocumentView) -> None:
        dialog = PasswordDialog(self._w)
        if self._w._ask(dialog) and (path := self._copy_of(view, tr("geschützt"))):
            self._protect(view, path, dialog.values(), tr("Mit Passwort gespeichert: {0}"))

    def remove_password(self, view: DocumentView) -> None:
        if path := self._copy_of(view, tr("ohne Passwort")):
            self._protect(view, path, None, tr("Ohne Passwort gespeichert: {0}"))

    def _protect(self, view: DocumentView, path: Path, values: dict | None, text: str) -> None:
        jobs = [("protect", {"session": view.session, "path": str(path), "values": values})]
        self._w._run_jobs(
            tr("Wird gespeichert …"), jobs,
            lambda _r: self._w._made(text.format(path.name), path.parent),
        )  # fmt: skip

    # ------------------------------------------------------------ properties
    def properties(self, view: DocumentView) -> None:
        def look(found: dict) -> None:
            dialog = PropertiesDialog(self._w, found, not view.state["blocked"])
            if self._w._ask(dialog):
                view.change("properties", values=dialog.values())

        self._request(view, "properties", {}, look)
