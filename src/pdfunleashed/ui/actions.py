"""One QAction per command, shared by toolbar, status bar, menus and shortcuts."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication, QObject, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence

from .icons import icon
from .tips import TIPS


@dataclass(frozen=True, slots=True)
class Spec:
    text: str
    icon: str
    shortcuts: tuple[str, ...] = ()
    group: str | None = None
    needs_document: bool = True
    checkable: bool = False
    short: str = ""  # label on buttons, if shorter than in menus


SPECS: dict[str, Spec] = {
    "open": Spec("Öffnen …", "folder-open", ("Ctrl+O",), needs_document=False, short="Öffnen"),
    "new": Spec("Neues Dokument …", "file-plus", ("Ctrl+N",), needs_document=False),
    "images_to_pdf": Spec("Bilder zu PDF …", "images", needs_document=False),
    "save": Spec("Speichern", "save", ("Ctrl+S",)),
    "save_as": Spec("Speichern unter …", "", ("Ctrl+Shift+S",)),
    "rename": Spec("Umbenennen …", "", ("F2",)),
    "reveal": Spec("Im Ordner zeigen", "folder-open"),
    "copy_path": Spec("Pfad kopieren", "copy"),
    "close_others": Spec("Andere Tabs schliessen", ""),
    "close_tab": Spec("Tab schliessen", "x", ("Ctrl+W", "Ctrl+F4")),
    "quit": Spec("Beenden", "", ("Alt+F4",), needs_document=False),
    "next_tab": Spec("Nächster Tab", "", ("Ctrl+Tab",)),
    "prev_tab": Spec("Vorheriger Tab", "", ("Ctrl+Shift+Tab",)),
    "print": Spec("Drucken …", "printer", ("Ctrl+P",), short="Drucken"),
    "merge": Spec("PDFs zusammenführen …", "combine", needs_document=False,
                  short="Zusammenführen"),
    "undo": Spec("Rückgängig", "undo-2", ("Ctrl+Z",)),
    "redo": Spec("Wiederholen", "redo-2", ("Ctrl+Y", "Ctrl+Shift+Z")),
    "copy": Spec("Kopieren", "copy", ("Ctrl+C",)),
    "find": Spec("Suchen", "search", ("Ctrl+F",)),
    "replace": Spec("Suchen und ersetzen", "replace", ("Ctrl+H",), short="Ersetzen"),
    "search_files": Spec("In Dateien suchen …", "folder-search", ("Ctrl+Shift+F",),
                         needs_document=False, short="In Dateien"),
    "find_next": Spec("Nächster Treffer", "chevron-down", ("F3",)),
    "find_prev": Spec("Vorheriger Treffer", "chevron-up", ("Shift+F3",)),
    "select": Spec("Auswählen", "mouse-pointer-2", ("V",), group="tool"),
    "hand": Spec("Hand", "hand", ("H",), group="tool"),
    "area": Spec("Bereich auswählen", "text-select", ("A",), group="tool", short="Bereich"),
    "paste": Spec("Einfügen", "clipboard", ("Ctrl+V",)),
    "edit_tool": Spec("Bearbeiten", "pencil", ("E",), group="tool"),
    "add_text": Spec("Text hinzufügen", "type", ("T",), group="tool", short="Text"),
    "add_image": Spec("Bild hinzufügen", "image", ("I",), group="tool", short="Bild"),
    "sign": Spec("Unterschrift einfügen", "signature", (), group="tool", short="Unterschrift"),
    "tick": Spec("Ankreuzen", "check", ("K",), group="tool"),
    "rect": Spec("Rechteck", "square", ("R",), group="tool"),
    "ellipse": Spec("Ellipse", "circle", ("O",), group="tool"),
    "line": Spec("Linie", "slash", ("L",), group="tool"),
    "arrow": Spec("Pfeil", "move-up-right", ("P",), group="tool"),
    "ink": Spec("Zeichnen", "pen-line", ("D",), group="tool"),
    "note": Spec("Kommentar", "message-square", ("N",), group="tool"),
    "stamp": Spec("Stempel", "stamp", ("S",), group="tool"),
    "highlight": Spec("Text hervorheben", "highlighter", ("M",), short="Hervorheben"),
    "underline": Spec("Text unterstreichen", "underline", ("U",), short="Unterstreichen"),
    "strikeout": Spec("Text durchstreichen", "strikethrough", ("X",), short="Durchstreichen"),
    "delete_object": Spec("Auswahl löschen", "trash-2"),
    "to_front": Spec("Nach vorne", "bring-to-front"),
    "to_back": Spec("Nach hinten", "send-to-back"),
    "object_panel": Spec("Position und Ausrichtung", "sliders-horizontal", ("Alt+Return",),
                         checkable=True, short="Position"),
    "crop_image": Spec("Bild zuschneiden", "crop", checkable=True),
    "image_replace": Spec("Bild ersetzen …", "replace", short="Bild ersetzen"),
    "search_command": Spec("Funktion suchen", "", ("Ctrl+K", "Ctrl+Q"), needs_document=False),
    "zoom_in": Spec("Ansicht vergrössern", "zoom-in", ("Ctrl++", "Ctrl+="), short="Vergrössern"),
    "zoom_out": Spec("Ansicht verkleinern", "zoom-out", ("Ctrl+-",), short="Verkleinern"),
    "zoom_100": Spec("Originalgrösse", "expand", ("Ctrl+0",), short="100 %"),
    "fit_page": Spec("Ganze Seite", "fullscreen", ("Ctrl+1",)),
    "fit_width": Spec("Seitenbreite", "move-horizontal", ("Ctrl+2",)),
    "continuous": Spec("Fortlaufend", "scan-text", checkable=True, needs_document=False),
    "side_by_side": Spec("Nebeneinander", "columns-2", ("Ctrl+Shift+N",), checkable=True),
    "sidebar": Spec("Seitenleiste", "panel-left", ("Ctrl+B",), checkable=True),
    "fullscreen": Spec("Vollbild", "maximize", ("F11",), checkable=True, needs_document=False),
    "first": Spec("Erste Seite", "chevron-first", ("Ctrl+Home",)),
    "prev": Spec("Vorherige Seite", "chevron-left", ("Ctrl+PgUp",)),
    "next": Spec("Nächste Seite", "chevron-right", ("Ctrl+PgDown",)),
    "last": Spec("Letzte Seite", "chevron-last", ("Ctrl+End",)),
    "back": Spec("Zurück zur vorigen Stelle", "arrow-left", ("Alt+Left",), short="Zurück"),
    "forward": Spec("Vor zur nächsten Stelle", "arrow-right", ("Alt+Right",), short="Vor"),
    "spread": Spec("Zwei Seiten", "book-open"),
    "colours": Spec("Seitenfarbe", "moon"),
    "present": Spec("Präsentieren", "presentation", ("F5",), checkable=True),
    "read_aloud": Spec("Vorlesen", "volume-2", ("Ctrl+Shift+U",), checkable=True),
    "ai_models": Spec("KI-Funktionen …", "wand-sparkles", needs_document=False),
    "shortcuts": Spec("Tastenkürzel und Hilfe", "keyboard", ("F1",), needs_document=False),
    "bookmark": Spec("Lesezeichen setzen", "bookmark", ("Ctrl+Shift+B",), short="Lesezeichen"),
    "comments": Spec("Kommentare anzeigen", "message-square", short="Alle zeigen"),
    "attachments": Spec("Angehängte Dateien", "paperclip", short="Anhänge"),
    "organize": Spec("Seiten organisieren", "layout-grid", ("Ctrl+Shift+O",), checkable=True,
                     short="Seiten"),
    "rotate_left": Spec("Nach links drehen", "rotate-ccw", ("Ctrl+Shift+L",), short="Links drehen"),
    "rotate_right": Spec("Nach rechts drehen", "rotate-cw", ("Ctrl+Shift+R",), short="Rechts drehen"),
    "turn": Spec("Frei drehen …", "refresh-cw", short="Frei drehen"),
    "duplicate": Spec("Seiten duplizieren", "copy-plus", ("Ctrl+D",), short="Duplizieren"),
    "interleave": Spec("Vorder- und Rückseiten mischen …", "shuffle", short="Mischen"),
    "delete_pages": Spec("Seiten löschen", "trash-2", short="Löschen"),
    "pages_earlier": Spec("Nach vorne verschieben", "arrow-left", ("Ctrl+Shift+Up",),
                          short="Nach vorne"),
    "pages_later": Spec("Nach hinten verschieben", "arrow-right", ("Ctrl+Shift+Down",),
                        short="Nach hinten"),
    "copy_pages": Spec("Seiten kopieren", "copy"),
    "paste_pages": Spec("Seiten einfügen", "file-plus", ("Ctrl+Shift+V",)),
    "insert_blank": Spec("Leere Seite einfügen …", "file-plus", short="Leere Seite"),
    "insert_pdf": Spec("Seiten aus PDF einfügen …", "file-input", short="Aus PDF"),
    "insert_images": Spec("Bilder als Seiten einfügen …", "image-plus", short="Bilder"),
    "insert_pages": Spec("Seiten hinzufügen", "file-plus", short="Einfügen"),
    "crop": Spec("Seiten zuschneiden …", "crop", short="Zuschneiden"),
    "page_size": Spec("Seitengrösse ändern …", "expand", short="Seitengrösse"),
    "page_text": Spec("Seitenzahlen und Wasserzeichen", "hash", short="Beschriften"),
    "page_numbers": Spec("Seitenzahlen …", "hash"),
    "header_footer": Spec("Kopf- und Fusszeile …", "type"),
    "watermark": Spec("Wasserzeichen …", "droplets"),
    "bates": Spec("Bates-Nummern …", "hash"),
    "export": Spec("Exportieren …", "file-export", ("Ctrl+E",), short="Exportieren"),
    "split": Spec("Dokument aufteilen …", "split", short="Aufteilen"),
    "ocr_all": Spec("Text erkennen", "scan-search", ("Ctrl+Shift+T",)),
    "ocr_page": Spec("Text dieser Seite erkennen", "scan-text", short="Nur diese Seite"),
    "ocr_area": Spec("Bereich erkennen", "text-select", group="tool"),
    "ocr_remove": Spec("Erkannten Text entfernen", "eraser", short="Text entfernen"),
    "clean_scan": Spec("Scan aufräumen …", "wand-sparkles", short="Aufräumen"),
    "redact": Spec("Zum Schwärzen markieren", "redact", ("B",), group="tool", short="Markieren"),
    "redact_find": Spec("Suchen und zum Schwärzen markieren …", "scan-search",
                        short="Suchen"),
    "redact_apply": Spec("Markiertes schwärzen …", "shield", short="Schwärzen"),
    "protect": Spec("Mit Passwort schützen …", "lock", short="Passwort"),
    "unprotect": Spec("Passwort entfernen …", "lock-open", short="Ohne Passwort"),
    "share_check": Spec("Vor dem Weitergeben prüfen …", "shield-check", short="Weitergeben"),
    "accessibility": Spec("Barrierefreiheit prüfen …", "accessibility", short="Barrierefreiheit"),
    "properties": Spec("Dokumenteigenschaften …", "info", short="Eigenschaften"),
    "signing": Spec("Signatur", "pen-line"),
    "sign_digital": Spec("Digital unterschreiben …", "pen-line"),
    "seal": Spec("Ort der digitalen Unterschrift wählen", "pen-line", group="tool"),
    "signatures": Spec("Digitale Signaturen prüfen …", "shield-check", short="Signaturen"),
    "fill": Spec("Formular ausfüllen", "text-cursor-input", ("F4",), short="Ausfüllen"),
    "flatten": Spec("Formular abschliessen", "check", short="Abschliessen"),
    "make_form": Spec("Formularfelder automatisch erstellen", "wand-sparkles",
                      short="Felder erstellen"),
    "form_fields": Spec("Formularfelder bearbeiten", "rectangle-ellipsis", group="tool",
                        short="Felder"),
    "pdfa": Spec("Als PDF/A speichern …", "archive", short="PDF/A"),
    "shrink": Spec("Datei verkleinern …", "shrink", short="Datei verkleinern"),
    "rebuild": Spec("Dokument neu aufbauen …", "file-text", short="Neu aufbauen"),
    "batch": Spec("Mehrere Dateien bearbeiten …", "layers", short="Mehrere Dateien",
                  needs_document=False),
    "measure": Spec("Messen", "ruler", ("G",), group="tool"),
    "table": Spec("Tabelle übernehmen", "table", short="Tabelle"),
    "bills": Spec("Rechnung", "qr-code"),
    "codes": Spec("QR-Rechnung lesen", "qr-code"),
    "qr_create": Spec("QR-Rechnung erstellen …", "qr-code"),
    "e_invoice": Spec("E-Rechnung anzeigen", "file-text"),
    "compare": Spec("Dokumente vergleichen …", "files", short="Vergleichen"),
    "theme": Spec("Hell/Dunkel umschalten", "sun-moon", ("Ctrl+Shift+D",), needs_document=False,
                  short="Hell/Dunkel"),
}  # fmt: skip


class ActionRegistry(QObject):
    def __init__(self, parent: QObject):
        super().__init__(parent)
        self._actions: dict[str, QAction] = {}
        self._tips: dict[str, str] = {}
        groups: dict[str, QActionGroup] = {}
        for name, spec in SPECS.items():
            action = QAction(QCoreApplication.translate("Actions", spec.text), parent)
            action.setObjectName(name)
            if spec.icon:
                action.setIcon(icon(spec.icon))
            if spec.short:
                action.setIconText(QCoreApplication.translate("Actions", spec.short))
            action.setCheckable(spec.checkable)
            action.setShortcuts(self.default_keys(name))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.setWhatsThis(QCoreApplication.translate("Actions", TIPS.get(name, "")))
            if spec.group:
                action.setCheckable(True)
                if spec.group not in groups:
                    groups[spec.group] = QActionGroup(parent)
                groups[spec.group].addAction(action)
            self._actions[name] = action
            self._describe(name)

    def _describe(self, name: str) -> None:
        """The tooltip: name, first key and what the action does."""
        action = self._actions[name]
        title = action.text().removesuffix("…").rstrip()
        if keys := action.shortcuts():
            title += f" ({keys[0].toString(QKeySequence.SequenceFormat.NativeText)})"
        self._tips[name] = "\n".join([title, *textwrap.wrap(action.whatsThis(), 56)])
        action.setToolTip(self._tips[name])

    def __getitem__(self, name: str) -> QAction:
        return self._actions[name]

    # ------------------------------------------------------------ own keys
    @staticmethod
    def default_keys(name: str) -> list[QKeySequence]:
        return [QKeySequence(k) for k in SPECS[name].shortcuts]

    def set_keys(self, name: str, keys: list[QKeySequence]) -> None:
        self._actions[name].setShortcuts(keys)
        self._describe(name)

    def owner(self, key: QKeySequence, but: str = "") -> str | None:
        """The action that has this key already."""
        for name, action in self._actions.items():
            if name != but and key in action.shortcuts():
                return name
        return None

    def apply_own(self, own: dict) -> None:
        """Keys the user chose, as stored: name -> keys in portable text."""
        for name, keys in own.items():
            if name in self._actions and isinstance(keys, list):
                self.set_keys(name, [QKeySequence(k) for k in keys if isinstance(k, str) and k])

    def own(self) -> dict[str, list[str]]:
        """The keys that differ from the defaults, to be stored."""
        portable = QKeySequence.SequenceFormat.PortableText
        out = {}
        for name, action in self._actions.items():
            keys = [k.toString(portable) for k in action.shortcuts()]
            if keys != [k.toString(portable) for k in self.default_keys(name)]:
                out[name] = keys
        return out

    def names(self) -> list[str]:
        return list(self._actions)

    def set_hint(self, name: str, what: str | None) -> None:
        """Say in the tooltip what an action would affect, e.g. which step is undone."""
        action = self._actions[name]
        base = self._tips[name]
        action.setToolTip(f"{base}\n{what}" if what else base)

    def set_document_open(self, is_open: bool) -> None:
        for name, spec in SPECS.items():
            if spec.needs_document:
                self._actions[name].setEnabled(is_open)
