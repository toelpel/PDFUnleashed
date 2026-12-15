"""One open PDF in the worker: the working copy, its native handle, page operations and saving."""

from __future__ import annotations

import datetime
import os
import shutil
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict
from pathlib import Path

import pymupdf

from pdfunleashed.domain import e_invoice, naming, page_range
from pdfunleashed.domain import payment_slip as slips
from pdfunleashed.infrastructure.storage import identity
from pdfunleashed.infrastructure.storage.working_copy import WorkingCopy, unchanged

from . import (
    accessibility,
    form_maker,
    forms,
    optimise,
    page_edit,
    page_layout,
    payment_slip,
    pdfa,
    rebuild,
    redaction,
    scan_clean,
    share_check,
    signatures,
    signing,
    text_layer,
)
from .errors import PdfError

MAX_BATES_DIGITS = 12
_DAMAGED = "Die Datei ist kein gültiges PDF oder stark beschädigt."
_EDIT = pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ASSEMBLE
_INHERITED = ("MediaBox", "CropBox", "Rotate", "Resources")
# MuPDF image orientation -> rotation for insert_image.
_TURNS = {2: 90, 3: 180, 4: 270}
MAX_IMAGE_PIXELS = 100_000_000
MAX_ATTACHMENT = 100 * 2**20
VALIDATE_SECONDS = 8.0

Order = list[int | None]  # new page order; None marks a page that was not there before


def open_pdf(path: Path, password: str | None) -> tuple[pymupdf.Document, bool]:
    """Open and authenticate. The flag tells whether the document's restrictions apply."""
    if not path.is_file():
        raise PdfError("not_found", "Die Datei wurde nicht gefunden.")
    try:
        doc = pymupdf.open(path, filetype="pdf")
    except Exception as exc:
        raise PdfError("damaged", _DAMAGED) from exc
    try:
        owner = False
        if doc.needs_pass:
            if password is None:
                raise PdfError("password_required", "Das PDF ist passwortgeschützt.")
            level = doc.authenticate(password)
            if not level:
                raise PdfError("password_wrong", "Das Passwort ist nicht korrekt.")
            owner = bool(level & 4)
        # A file that is not a PDF gets "repaired" into a document without usable pages.
        if not doc.is_pdf or doc.page_count == 0:
            raise PdfError("damaged", _DAMAGED)
        return doc, is_encrypted(doc) and not owner
    except PdfError:
        doc.close()
        raise
    except Exception as exc:
        doc.close()
        raise PdfError("damaged", _DAMAGED) from exc


def is_encrypted(doc: pymupdf.Document) -> bool:
    return bool((doc.metadata or {}).get("encryption"))


SMALLEST_SIDE = 9.0  # points: a box for something placed on every page is never smaller


class PdfDocument:
    def __init__(self, copy: WorkingCopy, password: str | None):
        self.copy, self.password = copy, password
        self._revs: dict[int, int] = {}  # page xref -> how often its content changed
        self.generation = 0  # counts the handles: what was read from an earlier one is stale
        self.doc, self._restricted = open_pdf(copy.path, password)

    @classmethod
    def open(cls, source: Path, folder: Path, password: str | None) -> PdfDocument:
        """Open ``source``; resume instead if ``folder`` already holds its working copy."""
        if WorkingCopy.exists(folder):
            try:
                return cls(WorkingCopy.load(folder), password)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise PdfError("recovery", "Die Arbeitskopie ist nicht mehr lesbar.") from exc
        open_pdf(source, password)[0].close()  # cheap checks before anything is copied
        try:
            return cls(WorkingCopy.create(folder, source), password)
        except OSError as exc:
            raise PdfError("io", "Die Arbeitskopie konnte nicht angelegt werden.") from exc

    def close(self) -> None:
        if not self.doc.is_closed:
            self.doc.close()

    def _reopen(self) -> None:
        self.close()
        self.generation += 1
        self.doc, self._restricted = open_pdf(self.copy.path, self.password)

    # ------------------------------------------------------------ description
    def blocked(self, filling: bool = False) -> str | None:
        """Why this document must not be changed (or only filled in), or None."""
        allowed = _EDIT | pymupdf.PDF_PERM_FORM if filling else _EDIT
        if self._restricted and not self.doc.permissions & allowed:
            return "Das PDF ist gegen Änderungen geschützt. Dafür braucht es das Besitzerpasswort."
        if self.doc.xref_get_key(self.doc.pdf_catalog(), "AcroForm/XFA")[0] != "null":
            return "PDFs mit XFA-Formular können nicht sicher geändert werden."
        return None

    def describe(self) -> dict:
        seen: dict[int, int] = {}
        pages = []
        for page in self.doc:
            xref = page.xref
            seen[xref] = n = seen.get(xref, 0) + 1
            pages.append({
                # Stable for this session: the working copy is never renumbered.
                "id": f"{xref}.{n}",
                "w": page.rect.width, "h": page.rect.height, "rotation": page.rotation, "rev": self._revs.get(xref, 0),
            })  # fmt: skip
        return {
            "pages": pages,
            "dirty": self.copy.dirty,
            "undo": self.copy.undo_label,
            "redo": self.copy.redo_label,
            "blocked": self.blocked(),
            "unfillable": self.blocked(filling=True),
            "form": bool(self.doc.is_form_pdf),
            "invoice": self._invoice_name(),
            "signed": self.doc.get_sigflags() > 0,
            "repaired": bool(self.doc.is_repaired),
            "encrypted": is_encrypted(self.doc),
            "printable": not self._restricted
            or bool(self.doc.permissions & (pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ)),
        }

    def _invoice_name(self) -> str:
        """The attached e-invoice (ZUGFeRD, Factur-X, XRechnung), by its file name."""
        try:
            names = self.doc.embfile_names()
        except RuntimeError, ValueError:
            return ""
        for name in names:
            info = self.doc.embfile_info(name)
            shown = info.get("ufilename") or info.get("filename") or name
            if e_invoice.is_invoice_name(shown) or e_invoice.is_invoice_name(name):
                return shown
        return ""

    def e_invoice(self) -> dict:
        """The attached e-invoice, read; and what on the pages does not match it."""
        shown = self._invoice_name()
        key = next((n for n in self.doc.embfile_names()
                    if shown in (n, self.doc.embfile_info(n).get("ufilename"),
                                 self.doc.embfile_info(n).get("filename"))), None)  # fmt: skip
        if not shown or key is None:
            raise PdfError("no_invoice", "Dieses PDF enthält keine E-Rechnung.")
        if self.doc.embfile_info(key).get("size", 0) > e_invoice.LARGEST:
            raise PdfError("bad_invoice", "Die E-Rechnung in diesem PDF ist nicht lesbar.")
        inv = e_invoice.parse(self.doc.embfile_get(key))
        if inv is None:
            raise PdfError("bad_invoice", "Die E-Rechnung in diesem PDF ist nicht lesbar.")
        text = "\n".join(self.doc[n].get_text() for n in range(min(self.doc.page_count, 20)))
        out = asdict(inv)
        out["issued"] = inv.issued.isoformat() if inv.issued else ""
        out["due"] = inv.due.isoformat() if inv.due else ""
        return {"name": shown, "invoice": out, **e_invoice.compare(inv, text)}

    def outline(self) -> list[dict]:
        out = []
        for level, title, page, dest in self.doc.get_toc(simple=False):
            to = dest.get("to") if isinstance(dest, dict) else None
            out.append({"level": level, "title": title, "page": page - 1,
                        "y": max(0.0, float(to.y)) if to else 0.0})  # fmt: skip
        return out

    def set_outline(self, entries: list[dict]) -> None:
        """New bookmarks; ``n`` in an entry means: leads where the present number n leads."""

        def apply(doc):
            old, new = doc.get_toc(simple=False), []
            for e in entries:
                level = min(max(1, e["level"]), new[-1][0] + 1 if new else 1)
                title = " ".join(str(e["title"]).split())[:250] or "–"
                if (n := e.get("n")) is not None and 0 <= n < len(old):
                    new.append([level, title, *old[n][2:]])
                    continue
                page = self._checked([e["page"]])[0]
                to = pymupdf.Point(0, max(0.0, float(e.get("y", 0))))
                new.append([level, title, page + 1, {"kind": pymupdf.LINK_GOTO, "to": to}])
            doc.set_toc(new)

        self._change("Lesezeichen ändern", apply)

    # ------------------------------------------------------------ files in the file
    def attachments(self) -> list[dict]:
        """Files kept in this document; ``key`` names one."""
        out = []
        for name in self.doc.embfile_names():
            info = self.doc.embfile_info(name)
            shown = _visible(info.get("ufilename") or info.get("filename") or name)
            out.append({"key": name, "name": shown, "size": info.get("size", 0), "page": -1,
                        "text": info.get("description") or ""})  # fmt: skip
        for page in self.doc:
            for annot in page.annots(types=[pymupdf.PDF_ANNOT_FILE_ATTACHMENT]):
                info = annot.file_info
                out.append({"key": f"{page.number}:{annot.xref}", "name": _visible(info["filename"]),
                            "size": info.get("size", 0), "page": page.number,
                            "text": annot.info.get("content", "")})  # fmt: skip
        return out

    def save_attachment(self, key: str, target: Path) -> None:
        """Writes a file out. It is never opened."""
        found = next((a for a in self.attachments() if a["key"] == key), None)
        if found is None:
            raise PdfError("not_found", "Diesen Anhang gibt es nicht mehr.")
        if found["page"] < 0:
            data = self.doc.embfile_get(key)
        else:
            page = self.doc[found["page"]]
            data = page.load_annot(int(key.partition(":")[2])).get_file()
        source = Path(self.copy.state.source)

        def write(tmp: Path) -> None:
            tmp.write_bytes(data)
            _pass_on_origin(source, tmp)

        self._new_file(target, write)

    def attach(self, paths: list[str]) -> None:
        files = []
        for path in map(Path, paths):
            try:
                size = path.stat().st_size
                if size > MAX_ATTACHMENT:
                    raise PdfError("too_large", f"«{path.name}» ist zu gross zum Anhängen.")
                files.append((path.name, path.read_bytes()))
            except OSError as exc:
                raise PdfError("io", f"«{path.name}» lässt sich nicht lesen.") from exc

        def apply(doc):
            taken = set(doc.embfile_names())
            for name, data in files:
                key, n = name, 2
                while key in taken:
                    key, n = f"{Path(name).stem} ({n}){Path(name).suffix}", n + 1
                taken.add(key)
                doc.embfile_add(key, data, filename=key, ufilename=key)

        self._change("Datei anhängen", apply)

    def detach(self, key: str) -> None:
        def apply(doc):
            if key not in doc.embfile_names():
                raise PdfError("not_found", "Diesen Anhang gibt es nicht mehr.")
            doc.embfile_del(key)

        self._change("Anhang entfernen", apply)

    # ------------------------------------------------------------ changes
    def _change(
        self,
        label: str,
        apply: Callable[[pymupdf.Document], Order | None],
        touched: Sequence[int] = (),
        filling: bool = False,
    ) -> None:
        """Run one change; it is committed completely or not at all.

        ``touched``: pages that look different afterwards.
        """
        if reason := self.blocked(filling):
            raise PdfError("protected", reason)
        xrefs = [self.doc.page_xref(i) for i in range(self.doc.page_count)]
        if len(set(xrefs)) != len(xrefs):
            raise PdfError("unsupported", "Der Aufbau dieses PDFs erlaubt keine sichere Änderung.")
        try:
            if not self.doc.can_save_incrementally():  # repaired file: rewrite it cleanly once
                tmp = self.copy.folder / "rewrite.pdf"
                self.doc.save(tmp, encryption=pymupdf.PDF_ENCRYPT_KEEP)
                self.doc.close()
                self.copy.rebase(tmp)
                self._reopen()
            labels = None
            if self.doc.get_page_labels():
                labels = [page.get_label() for page in self.doc]
                # PyMuPDF misreads escaped characters; a wrong label must never be written back.
                if any(not c.isascii() or c in "\\()<>" for text in labels for c in text):
                    raise PdfError(
                        "unsupported", "Die Seitenbezeichnungen dieses PDFs sind nicht lesbar."
                    )
            _make_pages_self_contained(self.doc)
            order = apply(self.doc)
            if labels and order is not None:
                self._relabel(labels, order)
            self.doc.saveIncr()
            # Always reopen: a second saveIncr on one handle would overwrite the first update.
            self._reopen()
            if self.doc.is_repaired:
                raise PdfError("internal", "Die Änderung ergab kein gültiges PDF.")
            changed = [xrefs[n] for n in touched]
            self.copy.commit(label, changed)
            self._bump(changed)
        except Exception as exc:
            self.close()
            self.copy.rollback()
            self._reopen()
            if isinstance(exc, PdfError):
                raise
            raise PdfError("failed", "Die Änderung war bei diesem PDF nicht möglich.") from exc

    def _relabel(self, labels: list[str], order: Order) -> None:
        """Keep every page's printed page number with its page."""
        rules = "".join(
            f"{i}<</P{pymupdf.get_pdf_str(labels[old] if old is not None else str(i + 1))}>>"
            for i, old in enumerate(order)
        )
        doc = self.doc  # not set_page_labels: it writes a broken file for labels like "A-(1"
        doc.xref_set_key(doc.pdf_catalog(), "PageLabels", f"<</Nums[{rules}]>>")

    def _checked(self, pages: Sequence[int]) -> list[int]:
        out = sorted(set(pages))
        if not out or out[0] < 0 or out[-1] >= self.doc.page_count:
            raise PdfError("bad_page", "Diese Seiten gibt es nicht.")
        return out

    def _check_position(self, at: int) -> None:
        if not 0 <= at <= self.doc.page_count:
            raise PdfError("bad_page", "Diese Position gibt es nicht.")

    def rotate(self, pages: Sequence[int], degrees: int) -> None:
        chosen = self._checked(pages)
        if degrees % 90:
            raise PdfError("bad_angle", "Seiten lassen sich nur in 90°-Schritten drehen.")

        def apply(doc):
            for n in chosen:
                page = doc[n]
                page.set_rotation((page.rotation + degrees) % 360)

        self._change("Seiten drehen", apply)

    def delete(self, pages: Sequence[int]) -> None:
        chosen = self._checked(pages)
        count = self.doc.page_count
        if len(chosen) == count:
            raise PdfError("last_page", "Mindestens eine Seite muss im Dokument bleiben.")

        def apply(doc):
            doc.delete_pages(chosen)
            return [i for i in range(count) if i not in set(chosen)]

        self._change("Seiten löschen", apply)

    def move(self, pages: Sequence[int], before: int) -> list[int]:
        """Move pages, keeping their order, in front of page ``before`` (count = to the end)."""
        chosen, count = self._checked(pages), self.doc.page_count
        self._check_position(before)
        moving = set(chosen)
        anchor = next((i for i in range(before, count) if i not in moving), None)
        rest = [i for i in range(count) if i not in moving]
        at = rest.index(anchor) if anchor is not None else len(rest)
        target = rest[:at] + chosen + rest[at:]
        if target == list(range(count)):
            return chosen

        def apply(doc):
            order = list(range(count))
            for page in chosen:
                doc.move_page(order.index(page), order.index(anchor) if anchor is not None else -1)
                order.remove(page)
                order.insert(order.index(anchor) if anchor is not None else len(order), page)
            return order

        self._change("Seiten verschieben", apply)
        return list(range(at, at + len(chosen)))

    def interleave(self, reverse: bool) -> list[int]:
        """Fronts in the first half, backs in the second: put each back behind its front."""
        count = self.doc.page_count
        if count < 2 or count % 2:
            raise PdfError(
                "odd_pages", "Dafür braucht es eine gerade Anzahl Seiten: zuerst alle "
                "Vorderseiten, dann alle Rückseiten."
            )  # fmt: skip
        target = page_range.interleaved(count, reverse)

        def apply(doc):
            order = list(range(count))
            for i, page in enumerate(target):
                at = order.index(page)
                if at != i:
                    doc.move_page(at, i)
                    order.insert(i, order.pop(at))
            return order

        self._change("Vorder- und Rückseiten mischen", apply)
        return list(range(count))

    def duplicate(self, pages: Sequence[int]) -> list[int]:
        """Copy pages directly behind the last chosen one."""
        chosen, count = self._checked(pages), self.doc.page_count
        at = chosen[-1] + 1

        def apply(doc):
            twin = None
            for i, n in enumerate(chosen):
                if doc.xref_get_key(doc.page_xref(n), "Annots")[0] != "null":
                    # Only a real import gives copied form fields names of their own.
                    twin = twin or open_pdf(self.copy.path, self.password)[0]
                    doc.insert_pdf(twin, from_page=n, to_page=n, start_at=_end(doc, at + i))
                else:
                    doc.fullcopy_page(n, -1)
                    if at + i != doc.page_count - 1:
                        doc.move_page(doc.page_count - 1, at + i)
            if twin:
                twin.close()
            return [*range(at), *[None] * len(chosen), *range(at, count)]

        self._change("Seiten duplizieren", apply)
        return list(range(at, at + len(chosen)))

    def _inserting(
        self, at: int, label: str, insert: Callable[[pymupdf.Document], None]
    ) -> list[int]:
        self._check_position(at)
        count = self.doc.page_count

        def apply(doc):
            insert(doc)
            return [*range(at), *[None] * (doc.page_count - count), *range(at, count)]

        self._change(label, apply)
        return list(range(at, at + self.doc.page_count - count))

    def insert_blank(self, at: int, width: float, height: float, count: int = 1) -> list[int]:
        if not (10 <= width <= 14400 and 10 <= height <= 14400 and 1 <= count <= 500):
            raise PdfError("bad_size", "Diese Seitengrösse wird nicht unterstützt.")

        def insert(doc):
            for i in range(count):
                doc.new_page(_end(doc, at + i), width=width, height=height)

        return self._inserting(at, "Leere Seite einfügen", insert)

    def qr_bill(self, page: int, order: dict, new_page: bool) -> list[int]:
        """Put a Swiss QR bill at the foot of ``page``, or on a new A4 page after it."""
        self._checked([page])
        try:
            slip = slips.check(slips.Order(**{
                **order,
                "payee": slips.Party(**order["payee"]),
                "payer": slips.Party(**order.get("payer", {})),
            }))  # fmt: skip
        except (slips.Problems, TypeError, KeyError) as exc:
            raise PdfError(
                "qr_input", "Die Angaben für die QR-Rechnung sind unvollständig."
            ) from exc
        label = "QR-Rechnung einfügen"
        if new_page:

            def insert(doc):
                width, height = payment_slip.A4
                payment_slip.draw(
                    doc.new_page(_end(doc, page + 1), width=width, height=height), slip
                )

            return self._inserting(page + 1, label, insert)

        def apply(doc):
            if not payment_slip.room(doc[page]):
                raise PdfError("qr_room", "Unten auf dieser Seite ist nicht genug Platz frei.")
            payment_slip.draw(doc[page], slip)

        self._change(label, apply, [page])
        return [page]

    def qr_room(self, page: int) -> bool:
        self._checked([page])
        return payment_slip.room(self.doc[page])

    def insert_from(self, at: int, other: pymupdf.Document, pages: Sequence[int]) -> list[int]:
        if not pages or min(pages) < 0 or max(pages) >= other.page_count:
            raise PdfError("bad_page", "Diese Seiten gibt es nicht.")

        def insert(doc):
            for i, n in enumerate(pages):
                doc.insert_pdf(other, from_page=n, to_page=n, start_at=_end(doc, at + i))

        return self._inserting(at, "Seiten einfügen", insert)

    def insert_file(
        self, at: int, path: Path, pages: Sequence[int] | None, password: str | None
    ) -> list[int]:
        other, restricted = open_pdf(path, password)
        with other:
            if restricted and not other.permissions & pymupdf.PDF_PERM_COPY:
                raise PdfError("protected", "Aus diesem PDF dürfen keine Seiten kopiert werden.")
            wanted = list(range(other.page_count)) if pages is None else pages
            return self.insert_from(at, other, wanted)

    def insert_images(
        self, at: int, paths: Sequence[Path], size: Sequence[float] | None
    ) -> list[int]:
        """One page per image, fitted to ``size`` (turned as needed) or as large as the image."""

        return self._inserting(
            at, "Bilder einfügen", lambda doc: add_image_pages(doc, at, paths, size)
        )

    # ------------------------------------------------------------ page layout
    def crop(self, pages: Sequence[int], margins: Sequence[float] | None) -> None:
        """Crop by margins as the pages are seen; None shows them completely again."""
        chosen = self._checked(pages)

        def apply(doc):
            for n in chosen:
                if margins is None:
                    page_layout.uncrop(doc, n)
                else:
                    page_layout.crop(doc, n, list(margins))

        label = "Seiten zuschneiden" if margins else "Zuschnitt aufheben"
        self._change(label, apply, chosen)

    def resize(self, pages: Sequence[int], size: Sequence[float], scale: bool, turn: bool) -> None:
        """New paper size; with ``turn`` each page keeps its orientation."""
        chosen = self._checked(pages)

        def apply(doc):
            for n in chosen:
                w, h = size
                wide = doc[n].rect.width > doc[n].rect.height
                if turn and wide != (w > h):
                    w, h = h, w
                page_layout.resize(doc, n, w, h, scale)

        self._change("Seitengrösse ändern", apply, chosen)

    def repeat(self, pages: Sequence[int], role: str, items: list[dict], start: int = 1) -> None:
        """Page numbers, headers or a watermark; what was there of this kind is replaced.

        Without items it is removed, also from pages that are not listed.
        """
        chosen = self._checked(pages)
        if not items:
            chosen = [
                n for n in range(self.doc.page_count) if page_layout.has_role(self.doc, n, role)
            ]
            if not chosen:
                raise PdfError("nothing", "Davon ist in diesem Dokument nichts vorhanden.")

        digits = max((int(i.get("digits", 0)) for i in items), default=0)
        if not 0 <= digits <= MAX_BATES_DIGITS or start + len(chosen) > 10**MAX_BATES_DIGITS:
            raise PdfError("bad_number", "Diese Nummer ist zu lang.")

        def apply(doc):
            for k, n in enumerate(chosen):
                values = self.placeholders(start + k, start + len(chosen) - 1, digits)
                page_layout.put_repeated(doc, n, role, items, values)

        name = {"number": "Seitenzahlen", "header": "Kopf-/Fusszeile",
                "bates": "Bates-Nummern"}.get(role, "Wasserzeichen")  # fmt: skip
        self._change(f"{name} {'einfügen' if items else 'entfernen'}", apply, chosen)

    def clean(self, pages: list[list], drop: Sequence[int] = ()) -> None:
        """Tidy up scans: ``[[page, angle, white], ...]``; ``drop``: pages to remove."""
        chosen = self._checked([*(n for n, *_ in pages), *drop])
        gone, count = set(drop), self.doc.page_count
        if len(gone) == count:
            raise PdfError("last_page", "Mindestens eine Seite muss im Dokument bleiben.")

        def apply(doc):
            for n, angle, white in pages:
                if n not in gone:
                    scan_clean.clean(doc, n, angle, white)
            if gone:
                doc.delete_pages(sorted(gone))
                return [i for i in range(count) if i not in gone]
            return None

        self._change("Scan aufräumen", apply, chosen)

    def turn(self, pages: Sequence[int], angle: float) -> None:
        """Turn pages clockwise by any angle; the paper stays as it is."""
        chosen = self._checked(pages)
        if any(self.doc[n].first_widget for n in chosen):
            raise PdfError(
                "form", "Seiten mit Formularfeldern lassen sich nur in 90°-Schritten drehen."
            )

        def apply(doc):
            for n in chosen:
                scan_clean.straighten(doc, n, -angle)

        self._change("Seiten drehen", apply, chosen)

    def placeholders(self, number: int, count: int, digits: int = 0) -> dict[str, str]:
        """``digits``: the Bates number has at least so many, with leading zeros."""
        return {
            "seite": str(number), "seiten": str(count), "bates": str(number).zfill(digits),
            "datum": time.strftime("%d.%m.%Y"), "datei": Path(self.copy.state.source).stem,
        }  # fmt: skip

    def recognise(self, pages: list[list]) -> None:
        """Store recognised text: ``[[page, words], ...]``; no words remove what is there."""
        self._checked([n for n, _ in pages])
        pages = [(n, w) for n, w in pages if w or text_layer.own_words(self.doc, n)]
        if not pages:
            raise PdfError("nothing", "In diesem Dokument ist kein erkannter Text.")

        def apply(doc):
            for n, words in pages:
                text_layer.put(doc, n, words)

        any_words = any(words for _, words in pages)
        self._change("Text erkennen" if any_words else "Erkannten Text entfernen", apply,
                     [n for n, _ in pages])  # fmt: skip

    # ------------------------------------------------------------ page content
    CORNERS = ("bottom_right", "bottom_left", "top_right")

    def on_every_page(self, pages: Sequence[int], obj: dict, width: float, corner: str) -> None:
        """The same small object, e.g. initials, in a corner of each page: one change.

        ``obj``: an ink or image object (``path`` for a picture), without box; ``width`` in
        points, the height follows from ``ratio``. A picture is stored once and shared.
        """
        chosen = self._checked(pages)
        if (
            corner not in self.CORNERS
            or not 4 <= width <= 300
            or obj.get("type") not in ("ink", "image")
        ):
            raise PdfError("bad_request", "Diese Angaben ergeben kein Kürzel.")
        ratio = float(obj.pop("ratio"))
        if not 0.01 <= ratio <= 100:
            raise PdfError("bad_request", "Diese Angaben ergeben kein Kürzel.")
        margin = 10 * 72 / 25.4
        bw, bh = width, width * ratio
        # Below 8 points a box counts as a click and gets the picture's own size: keep both
        # sides above it, in the same proportions.
        grow = max(1.0, SMALLEST_SIDE / bw, SMALLEST_SIDE / bh)
        bw, bh = bw * grow, bh * grow

        def apply(doc):
            first = None
            for n in chosen:
                w, h = doc[n].rect.width, doc[n].rect.height  # as the page is seen
                x = margin if corner == "bottom_left" else w - margin - bw
                y = margin if corner == "top_right" else h - margin - bh
                item = {**obj, "box": [x, y, x + bw, y + bh]}
                if first and item["type"] == "image":
                    item.pop("path", None)
                    item["clone"] = {"page": first[0], "id": first[1]}
                made = page_edit.apply(doc, n, "add", {"objects": [item]})["made"]
                first = first or (n, made[0])

        self._change("Kürzel auf allen Seiten", apply, chosen)

    def edit(self, page: int, action: str, args: dict) -> dict:
        """Change what one page shows; see :mod:`page_edit`."""
        self._checked([page])
        if action == "field":
            return self._fill(page, **args)
        made: dict = {}

        def apply(doc):
            made.update(page_edit.apply(doc, page, action, args))

        label = args.pop("label", None) or page_edit.LABELS.get(action, "Seite ändern")
        self._change(label, apply, [page])
        return made

    def _fill(self, page: int, xref: int, value: str) -> dict:
        touched: list[int] = []

        def apply(doc):
            touched.extend(forms.set_value(doc, page, xref, value)["pages"])

        self._change("Formular ausfüllen", apply, touched, filling=True)
        return {}

    def flatten(self) -> None:
        every = range(self.doc.page_count)
        self._change("Formular abschliessen", forms.flatten, every)

    def make_form(self) -> dict:
        """Form fields on the empty places of pages that have none; see ``form_maker``."""
        found: dict = {}

        def apply(doc: pymupdf.Document) -> None:
            found.update(form_maker.make(doc))

        self._change("Formularfelder erstellen", apply, range(self.doc.page_count))
        return found

    def replace(
        self, pages: list[list], replacement: str, substitute: bool = False,
        progress: Callable[[int], None] | None = None,
    ) -> list[list[dict]]:  # fmt: skip
        """Replace hits on several pages as one step: ``[[page, hits], ...]``.

        What cannot be replaced safely stays as it is; the answers say why.
        """
        from .replacing import replace_on_page

        self._checked([n for n, _ in pages])
        answers: list[list[dict]] = []

        def apply(doc):
            for n, hits in pages:
                done = sum(map(len, answers))
                step = progress and (lambda k, done=done: progress(done + k))
                answers.append(replace_on_page(doc, n, hits, replacement, substitute, step))
            every = [a for page in answers for a in page]
            if len(every) == 1 and "problem" in every[0]:
                raise PdfError(every[0]["code"], every[0]["problem"])
            if not any("how" in a for a in every):
                raise PdfError("refused", "Keine dieser Stellen lässt sich sicher ersetzen.")

        self._change("Text ersetzen", apply, [n for n, _ in pages])
        return answers

    @contextmanager
    def trial(self, page: int, action: str, args: dict):
        """The page as it would look; nothing is kept."""
        self._checked([page])
        if reason := self.blocked():
            raise PdfError("protected", reason)
        try:
            made = page_edit.apply(self.doc, page, action, args)
            yield self.doc[page], made
        finally:
            self._reopen()

    def _bump(self, xrefs: Sequence[int]) -> None:
        for xref in xrefs:
            self._revs[xref] = self._revs.get(xref, 0) + 1

    # ------------------------------------------------------------ properties and passwords
    def properties(self) -> dict:
        """What the document says about itself, and facts about it."""
        meta, doc = self.doc.metadata or {}, self.doc
        size = self.copy.path.stat().st_size
        few = doc.page_count <= 500  # counting takes about a millisecond a page
        words = sum(len(p.get_text("words")) for p in doc) if few else 0
        facts = [
            ("Datei", self.copy.state.source),
            ("Grösse", f"{size / 2**20:.1f} MB" if size >= 2**20 else f"{size / 1024:.0f} kB"),
            ("Seiten", str(doc.page_count)),
            ("Wörter", str(words) if words else ""),
            ("PDF-Version", (meta.get("format") or "").removeprefix("PDF ")),
            ("Erstellt", _date(meta.get("creationDate"))),
            ("Geändert", _date(meta.get("modDate"))),
            ("Programm", " / ".join(v for k in ("creator", "producer") if (v := meta.get(k)))),
            ("Schutz", "Mit Passwort" if is_encrypted(doc) else "Keiner"),
        ]
        return {
            **{k: meta.get(k) or "" for k in ("title", "author", "subject", "keywords")},
            "facts": [[a, b] for a, b in facts if b],
        }  # fmt: skip

    def set_properties(self, values: dict[str, str]) -> None:
        def apply(doc):
            kept = {
                k: v for k, v in (doc.metadata or {}).items()
                if v and k not in ("format", "encryption")
            }  # fmt: skip
            doc.set_metadata({**kept, **values, "modDate": pymupdf.get_pdf_now()})
            doc.del_xml_metadata()  # it repeats the old values, and viewers prefer it

        self._change("Dokumenteigenschaften ändern", apply)

    def protect(self, target: Path, values: dict | None) -> None:
        """Write a copy with a new password; None: with none at all."""
        if self._restricted:
            raise PdfError("protected", "Dafür braucht es das Besitzerpasswort dieses PDFs.")
        if values is None and not is_encrypted(self.doc):
            raise PdfError("nothing", "Dieses PDF hat kein Passwort.")
        how: dict = {"encryption": pymupdf.PDF_ENCRYPT_NONE}
        password = None
        if values is not None:
            password = values["user"]
            may = {
                "print": pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ,
                "copy": pymupdf.PDF_PERM_COPY,
                "change": pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE
                | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE,
            }  # fmt: skip
            rights = pymupdf.PDF_PERM_ACCESSIBILITY
            for name in values["rights"]:
                rights |= may[name]
            how = {
                "encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password,
                "owner_pw": values["owner"] or password, "permissions": rights,
            }  # fmt: skip
        problem = PdfError("invalid", "Die gespeicherte Datei hat die Prüfung nicht bestanden.")

        def write(tmp: Path) -> None:
            with open_pdf(self.copy.path, self.password)[0] as doc:
                _strip_unreachable_pages(doc)
                doc.save(tmp, garbage=1, **how)
            with open_pdf(tmp, password)[0] as doc:
                if doc.page_count != self.doc.page_count or is_encrypted(doc) != bool(password):
                    raise problem
                end = time.monotonic() + VALIDATE_SECONDS
                for n in _spread(doc.page_count):
                    a, b = (d[n].get_pixmap(dpi=36).samples for d in (self.doc, doc))
                    if a != b:
                        raise problem
                    if time.monotonic() > end:
                        break

        self._new_file(target, write)

    def rename(self, target: Path) -> None:
        """Give the file on disk another name in its folder."""
        source = Path(self.copy.state.source)
        target = source.with_name(target.name)
        try:
            same = source.exists() and target.exists() and source.samefile(target)
            if target.exists() and not same:
                raise PdfError("exists", "Eine Datei mit diesem Namen gibt es schon.")
            os.rename(source, target)  # Windows: never over another file
        except FileExistsError as exc:
            raise PdfError("exists", "Eine Datei mit diesem Namen gibt es schon.") from exc
        except FileNotFoundError as exc:
            raise PdfError("not_found", "Die Datei liegt nicht mehr an ihrem Platz.") from exc
        except OSError as exc:
            raise PdfError("locked", "Die Datei lässt sich nicht umbenennen.") from exc
        self.copy.mark_renamed(target)

    def names(self) -> list[str]:
        """Names this document could have."""
        sized = []
        if self.doc.page_count:
            for block in self.doc[0].get_text("dict", sort=True)["blocks"]:
                for line in block.get("lines", ()):
                    spans = [s for s in line["spans"] if s["text"].strip()]
                    if spans:
                        text = "".join(s["text"] for s in line["spans"]).strip()
                        sized.append((text, max(s["size"] for s in spans)))
        stated = ((self.doc.metadata or {}).get("title") or "").strip()
        current = Path(self.copy.state.source).stem
        return naming.suggest(sized, stated, datetime.date.today(), current)

    def _new_file(self, target: Path, write: Callable[[Path], None]) -> None:
        """Let ``write`` make a temporary neighbour of ``target``, then put it in its place."""
        if os.path.normcase(target) == os.path.normcase(self.copy.state.source):
            raise PdfError("bad_target", "Das Original wird nicht überschrieben.")
        tmp = target.with_name(f".{target.stem[:40]}-{uuid.uuid4().hex[:8]}.tmp")
        try:
            write(tmp)
            with tmp.open("rb+") as f:
                os.fsync(f.fileno())
            _replace(tmp, target)
        except PermissionError as exc:
            raise PdfError(
                "locked", "Die Datei ist schreibgeschützt oder in einem anderen Programm geöffnet."
            ) from exc
        except OSError as exc:
            raise PdfError("io", "Die Datei konnte nicht geschrieben werden.") from exc
        except (RuntimeError, ValueError, IndexError) as exc:
            raise PdfError("failed", "Das war bei diesem PDF nicht möglich.") from exc
        finally:
            tmp.unlink(missing_ok=True)

    # ------------------------------------------------------------ making it smaller
    def _small(self, level: str) -> Path:
        return self.copy.folder / f"small-{level}.pdf"

    def optimise(self, level: str) -> dict:
        """Prepare a smaller version next to the working copy; sizes before and after."""
        out = self._small(level)
        try:
            with open_pdf(self.copy.path, self.password)[0] as doc:
                _strip_unreachable_pages(doc)
                optimise.make(doc, out, level, self.password)
        except (RuntimeError, ValueError, OSError) as exc:
            raise PdfError("failed", "Das war bei diesem PDF nicht möglich.") from exc
        path = Path(self.copy.state.source) if self.copy.untouched else self.copy.path
        if not path.exists():
            path = self.copy.path
        return {
            "before": path.stat().st_size, "after": out.stat().st_size,
            "pictures": optimise.picture_pages(self.doc),
        }  # fmt: skip

    def optimised(self, level: str) -> pymupdf.Document:
        return open_pdf(self._small(level), self.password)[0]

    def optimise_save(self, level: str, target: Path) -> None:
        self._new_file(target, lambda tmp: shutil.copyfile(self._small(level), tmp))

    def optimise_drop(self) -> None:
        for level in optimise.LEVELS:
            self._small(level).unlink(missing_ok=True)

    # ------------------------------------------------------------ setting it anew
    @property
    def _rebuilt(self) -> Path:
        return self.copy.folder / "rebuilt.pdf"

    def rebuild(self, options: dict, progress: Callable[[int], None] | None = None) -> dict:
        """Prepare a new PDF with the content of this one; what is in it and what is not."""
        if self._restricted and not self.doc.permissions & pymupdf.PDF_PERM_COPY:
            raise PdfError("protected", "Aus diesem PDF darf nichts kopiert werden.")
        try:
            with open_pdf(self.copy.path, self.password)[0] as doc:
                return rebuild.make(doc, self._rebuilt, options, progress)
        except (RuntimeError, ValueError, OSError) as exc:
            raise PdfError("failed", "Das war bei diesem PDF nicht möglich.") from exc

    def rebuilt(self) -> pymupdf.Document:
        return open_pdf(self._rebuilt, None)[0]

    def rebuild_save(self, target: Path) -> None:
        self._new_file(target, lambda tmp: shutil.copyfile(self._rebuilt, tmp))

    def rebuild_drop(self) -> None:
        self._rebuilt.unlink(missing_ok=True)

    # ------------------------------------------------------------ redaction
    def mark(self, pages: list[list]) -> None:
        """Mark places on several pages for redaction as one step: ``[[page, rects], ...]``."""
        self._checked([n for n, _ in pages])

        def apply(doc):
            for n, rects in pages:
                redaction.add_marks(doc[n], rects)

        self._change("Zum Schwärzen markieren", apply, [n for n, _ in pages])

    def redact(
        self, target: Path, progress: Callable[[int], None] | None = None, keep: list[str] = ()
    ) -> dict:
        """Write a new file without what is marked. This document stays as it is.

        A marked word still hidden in the file writes nothing; the answer names it, so that
        the user may choose to keep it.
        """
        if reason := self.blocked():
            raise PdfError("protected", reason)
        report: dict = {}

        def write(tmp: Path) -> None:
            with open_pdf(self.copy.path, self.password)[0] as doc:
                made = redaction.apply(doc, tmp, progress, keep)
            with open_pdf(tmp, self.password)[0] as written:
                report.update(redaction.check(written, made))

        try:
            self._new_file(target, write)
        except redaction.Hidden as exc:
            return {"hidden": exc.word, "where": exc.where}
        return report

    # ------------------------------------------------------------ accessibility
    def accessibility(self) -> dict:
        return accessibility.look(self.doc)

    def make_accessible(self, wanted: dict) -> None:
        self._change("Barrierefreiheit verbessern", lambda doc: accessibility.fix(doc, wanted))

    # ------------------------------------------------------------ passing it on
    def share_check(self) -> dict:
        return share_check.look(self.doc, self.copy.untouched)

    def clean_copy(self, target: Path, chosen: list[str]) -> dict:
        """Write a new file without what was chosen. This document stays as it is."""
        if reason := self.blocked():
            raise PdfError("protected", reason)
        if not chosen:
            raise PdfError("nothing", "Es ist nichts zum Entfernen gewählt.")
        report: dict = {}

        def write(tmp: Path) -> None:
            with open_pdf(self.copy.path, self.password)[0] as doc:
                share_check.clean(doc, tmp, chosen)
            with open_pdf(tmp, self.password)[0] as written:
                report.update(share_check.check(self.doc, written, chosen))

        self._new_file(target, write)
        return report

    # ------------------------------------------------------------ archiving
    def archive(self) -> dict:
        return pdfa.look(self.doc)

    def archive_copy(self, target: Path) -> dict:
        """Write a PDF/A copy, read it back and check it. This document stays as it is."""
        report: dict = {}

        def write(tmp: Path) -> None:
            report.update(pdfa.convert(self.doc, tmp))
            with pymupdf.open(tmp) as written:
                pdfa.check(self.doc, written, report["part"])

        self._new_file(target, write)
        return report

    # ------------------------------------------------------------ signing
    def sign(self, target: Path, keys: Path, options: dict) -> dict:
        """Write a signed copy of the saved file. Earlier signatures stay valid."""
        if self.copy.dirty:
            raise PdfError("sign_unsaved", "Bitte zuerst speichern, dann unterschreiben.")
        source = Path(self.copy.state.source)
        if not source.is_file() or not unchanged(source, self.copy.state.known):
            raise PdfError("sign_outside", "Die Datei wurde ausserhalb geändert. Bitte neu öffnen.")
        if is_encrypted(self.doc):
            raise PdfError(
                "sign_encrypted", "PDFs mit Passwort können noch nicht unterschrieben werden."
            )
        if self._restricted:
            raise PdfError("protected", "Dafür braucht es das Besitzerpasswort dieses PDFs.")
        try:
            certs, key = identity.chain(keys), identity.key(keys)
        except (OSError, ValueError, identity.IdentityError) as exc:
            raise PdfError("sign_key", "Das Zertifikat zum Unterschreiben fehlt.") from exc
        if not certs:
            raise PdfError("sign_key", "Das Zertifikat zum Unterschreiben fehlt.")
        before = signatures.check(self.doc, source)
        report: dict = {}

        def write(tmp: Path) -> None:
            with open_pdf(source, None)[0] as doc:
                if doc.can_save_incrementally():
                    shutil.copyfile(source, tmp)
                elif before:  # rewriting it would break the signatures it has
                    raise PdfError("sign_rewrite", "Dieses signierte PDF ist beschädigt.")
                else:
                    doc.save(tmp, garbage=1)
            name = signing.sign(tmp, key, certs, options)
            with open_pdf(tmp, None)[0] as doc:
                found = signatures.check(doc, tmp)
            mine = [s for s in found if s["field"] == name]
            others = [s for s in found if s["field"] != name]
            kept = sum(s["intact"] for s in others) >= sum(s["intact"] for s in before)
            if len(mine) != 1 or not (mine[0]["intact"] and mine[0]["whole"]) or not kept:
                raise PdfError("invalid", "Die gespeicherte Datei hat die Prüfung nicht bestanden.")
            report.update(mine[0])

        self._new_file(target, write)
        return report

    # ------------------------------------------------------------ history
    def undo(self) -> None:
        if self.copy.undo_label:
            pages = self.copy.state.steps[self.copy.state.pos - 1].pages
            self._travel(self.copy.undo)
            self._bump(pages)

    def redo(self) -> None:
        if self.copy.redo_label:
            pages = self.copy.state.steps[self.copy.state.pos].pages
            self._travel(self.copy.redo)
            self._bump(pages)

    def _travel(self, step: Callable[[], None]) -> None:
        self.close()  # Windows cannot cut a file that is open
        try:
            step()
        finally:
            self._reopen()

    # ------------------------------------------------------------ save
    def save(self, target: Path, *, overwrite: bool) -> None:
        """Write to a temporary neighbour, check it, then replace the target in one step."""
        state = self.copy.state
        same = os.path.normcase(target) == os.path.normcase(state.source)
        try:
            if same and not overwrite and target.exists() and not unchanged(target, state.known):
                raise PdfError(
                    "changed", "Die Datei wurde inzwischen von einem anderen Programm geändert."
                )
            tmp = target.with_name(f".{target.stem[:40]}-{uuid.uuid4().hex[:8]}.tmp")
            try:
                self._write(tmp)
                self._validate(tmp)
                _replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
            self.copy.mark_saved(target)
        except PermissionError as exc:
            raise PdfError(
                "locked",
                "Die Datei ist schreibgeschützt oder in einem anderen Programm geöffnet.",
            ) from exc
        except OSError as exc:
            raise PdfError("io", "Die Datei konnte nicht geschrieben werden.") from exc

    def _write(self, tmp: Path) -> None:
        if self.copy.untouched:
            shutil.copyfile(self.copy.path, tmp)  # nothing changed: keep it byte for byte
        else:
            doc, _ = open_pdf(self.copy.path, self.password)  # saving renumbers the handle
            try:
                _strip_unreachable_pages(doc)
                doc.save(tmp, garbage=1, encryption=pymupdf.PDF_ENCRYPT_KEEP)
            except (RuntimeError, ValueError) as exc:
                raise PdfError("io", "Die Datei konnte nicht geschrieben werden.") from exc
            finally:
                doc.close()
        with tmp.open("rb+") as f:
            os.fsync(f.fileno())

    def _validate(self, tmp: Path) -> None:
        """The written file must show the same pages. All geometry, content as time permits."""
        problem = PdfError("invalid", "Die gespeicherte Datei hat die Prüfung nicht bestanden.")
        if self.copy.untouched:
            if tmp.stat().st_size != self.copy.length:
                raise problem
            return
        try:
            doc, _ = open_pdf(tmp, self.password)
        except PdfError as exc:
            raise problem from exc
        mine, count = self.doc, self.doc.page_count
        with doc:
            if doc.page_count != count or doc.is_repaired:
                raise problem
            if is_encrypted(doc) != is_encrypted(mine):
                raise problem
            for a, b in zip(mine, doc, strict=True):
                if (a.rotation, a.mediabox, a.cropbox) != (b.rotation, b.mediabox, b.cropbox):
                    raise problem
            end = time.monotonic() + VALIDATE_SECONDS
            for n in _spread(count):
                a, b = (d[n].get_pixmap(dpi=36) for d in (mine, doc))
                if a.samples != b.samples or mine[n].get_text() != doc[n].get_text():
                    raise problem
                if time.monotonic() > end:
                    break


def add_image_pages(
    doc: pymupdf.Document, at: int, paths: Sequence[Path], size: Sequence[float] | None
) -> None:
    for i, path in enumerate(paths):
        data, w, h, dpi, turn = _read_image(path)
        if turn % 180:
            w, h = h, w
        if size:
            pw, ph = sorted(size)
            if w > h:
                pw, ph = ph, pw
        else:
            pw, ph = (max(10, min(14400, v * 72 / dpi)) for v in (w, h))
        page = doc.new_page(_end(doc, at + i), width=pw, height=ph)
        page.insert_image(page.rect, stream=data, rotate=turn)


def _read_image(path: Path) -> tuple[bytes, int, int, float, int]:
    """Data, stored width and height, resolution, and the turn that shows a photo upright."""
    try:
        data = path.read_bytes()
        if not data.startswith((b"\x89PNG", b"\xff\xd8\xff")):
            raise ValueError("neither PNG nor JPEG")
        # Not image_profile(): it is broken for PNG and JPEG in this PyMuPDF version.
        buffer = pymupdf.mupdf.fz_new_buffer_from_copied_data(data)
        image = pymupdf.mupdf.fz_new_image_from_buffer(buffer)
        w, h = image.w(), image.h()
        orientation = pymupdf.mupdf.fz_image_orientation(image)
        xres, _ = pymupdf.mupdf.fz_image_resolution(image)
    except Exception as exc:
        raise PdfError("bad_image", f"{path.name} ist kein lesbares PNG oder JPEG.") from exc
    if w * h > MAX_IMAGE_PIXELS:
        raise PdfError("too_large", f"{path.name} ist zu gross.")
    return data, w, h, min(600, max(72, xres or 96)), _TURNS.get(orientation, 0)


def _end(doc: pymupdf.Document, at: int) -> int:
    return -1 if at >= doc.page_count else at


def _spread(count: int) -> list[int]:
    """All pages, ordered so that an early stop still covers the whole document."""
    out: dict[int, None] = {}
    step = count
    while step:
        out.update(dict.fromkeys(range(0, count, step)))
        step //= 2
    return list(out)


def _make_pages_self_contained(doc: pymupdf.Document) -> None:
    """Copy attributes inherited from the page tree onto each page, then clear the tree.

    Otherwise a page that moves to another branch would silently lose its size or rotation,
    and an inserted page would pick up a foreign one.
    """
    nodes: set[int] = set()
    for i in range(doc.page_count):
        page = doc.page_xref(i)
        missing = [k for k in _INHERITED if doc.xref_get_key(page, k)[0] == "null"]
        node, seen = page, set()
        while (parent := doc.xref_get_key(node, "Parent"))[0] == "xref" and node not in seen:
            seen.add(node)
            node = int(parent[1].split()[0])
            nodes.add(node)
            for key in list(missing):
                kind, value = doc.xref_get_key(node, key)
                if kind != "null":
                    doc.xref_set_key(page, key, value)
                    missing.remove(key)
    for node in nodes:
        for key in _INHERITED:
            if doc.xref_get_key(node, key)[0] != "null":
                doc.xref_set_key(node, key, "null")


def _strip_unreachable_pages(doc: pymupdf.Document) -> None:
    """Empty deleted pages that something (structure tree, links) still refers to.

    Garbage collection keeps such pages, and with them content the user believes deleted.
    """
    live = {doc.page_xref(i) for i in range(doc.page_count)}
    for xref in range(1, doc.xref_length()):
        if xref not in live and doc.xref_get_key(xref, "Type") == ("name", "/Page"):
            for key in ("Contents", "Resources", "Annots", "Thumb"):
                if doc.xref_get_key(xref, key)[0] != "null":
                    doc.xref_set_key(xref, key, "null")


def _date(value: str | None) -> str:
    """``D:20250131120000+01'00'`` as people write it."""
    digits = "".join(c for c in (value or "")[:18] if c.isdigit())
    if len(digits) < 8:
        return ""
    day = f"{digits[6:8]}.{digits[4:6]}.{digits[:4]}"
    return f"{day}, {digits[8:10]}:{digits[10:12]}" if len(digits) >= 12 else day


# Marks that turn the direction of text: «rechnung», U+202E, «fdp.exe» shows as «rechnungexe.pdf».
_DIRECTION_MARKS = dict.fromkeys(
    map(ord, "\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
)


def _visible(name: str) -> str:
    """A name from the document as it really is."""
    return name.translate(_DIRECTION_MARKS)


def _pass_on_origin(source: Path, target: Path) -> None:
    """A file taken out of a PDF from the internet is from the internet too.

    Windows notes where a download comes from in a stream next to the file («Mark of the Web»), and
    warns before such a file runs. Without the note, a program inside a PDF would run unasked.
    """
    try:
        note = Path(f"{source}:Zone.Identifier").read_bytes()
    except OSError:
        return  # not from the internet, or a drive without streams
    with suppress(OSError):
        Path(f"{target}:Zone.Identifier").write_bytes(note)


def _replace(tmp: Path, target: Path) -> None:
    for attempt in range(6):  # virus scanners hold new files for a moment
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.2)
