"""All PDF requests of the app. Lives in the worker process."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import pymupdf

from pdfunleashed.domain import passages, sensitive
from pdfunleashed.domain.search import Haystack, find
from pdfunleashed.domain.text_selection import PageText

from . import (
    annotations,
    comparing,
    export,
    forms,
    page_edit,
    page_layout,
    rebuild,
    redaction,
    scan_clean,
    signatures,
    symbols,
    tables,
    text_flow,
    text_layer,
    text_section,
    viewports,
)
from . import blanks as blank_places
from .document import PdfDocument, open_pdf
from .errors import PdfError
from .text_edit import EditRefused

MAX_RENDER_PIXELS = 40_000_000
OCR_DPI, MAX_OCR_PIXELS, MAX_PICTURE_DPI = 300, 36_000_000, 1200
# Searched text kept per page: about 5 bytes a character, so at most some 50 MB.
HAYSTACK_CHARS = 10_000_000


def _ink(rect) -> list[float]:
    """A line of text without the empty space above and below its letters."""
    x0, y0, x1, y1 = rect
    return [x0, y0 + 0.08 * (y1 - y0), x1, y1 - 0.04 * (y1 - y0)]


SHARE_CHECK_PAGES = 300  # personal data is looked for on the first pages only


class PdfEngine:
    def __init__(self):
        pymupdf.TOOLS.mupdf_display_errors(False)
        self._docs: dict[str, PdfDocument] = {}
        self.progress: Callable[[int], None] | None = None
        self._display_list: tuple[str, int, pymupdf.DisplayList] | None = None
        # (session, generation of its handle, page, case) -> the page's text as search sees it
        self._haystacks: OrderedDict[tuple, Haystack] = OrderedDict()
        self._haystack_chars = 0

    # ------------------------------------------------------------ documents
    def open(self, session: str, path: str, folder: str, password: str | None = None) -> dict:
        doc = PdfDocument.open(Path(path), Path(folder), password)
        self.close(session)
        self._docs[session] = doc
        return {**doc.describe(), "path": doc.copy.state.source}

    def close(self, session: str) -> None:
        self._display_list = None
        self._forget_haystacks(session)
        if doc := self._docs.pop(session, None):
            doc.close()

    def inspect(self, path: str, password: str | None = None) -> dict:
        doc, _ = open_pdf(Path(path), password)
        with doc:
            return {"count": doc.page_count}

    def save(self, session: str, path: str, overwrite: bool = False) -> dict:
        doc = self._doc(session)
        doc.save(Path(path), overwrite=overwrite)
        return {**doc.describe(), "path": path, "marked": redaction.has_marks(doc.doc)}

    def rename(self, session: str, name: str) -> dict:
        doc = self._doc(session)
        doc.rename(Path(name))
        return {"path": doc.copy.state.source}

    def names(self, session: str) -> list[str]:
        return self._doc(session).names()

    # ------------------------------------------------------------ changes
    def change(self, session: str, kind: str, **args) -> dict:
        """Apply one change and describe the new state; ``select`` lists the affected pages."""
        doc = self._doc(session)
        self._display_list = None
        select: list[int] | None = None
        extra: dict = {}
        match kind:
            case "rotate":
                doc.rotate(**args)
                select = args["pages"]
            case "delete":
                doc.delete(**args)
                select = [min(*args["pages"], doc.doc.page_count - 1)]
            case "move":
                select = doc.move(**args)
            case "duplicate":
                select = doc.duplicate(**args)
            case "interleave":
                select = doc.interleave(**args)
            case "every_page":
                doc.on_every_page(**args)
            case "blank":
                select = doc.insert_blank(**args)
            case "qr_bill":
                select = doc.qr_bill(**args)
            case "file":
                select = doc.insert_file(**{**args, "path": Path(args["path"])})
            case "session":
                select = self._insert_session(doc, session, **args)
            case "images":
                select = doc.insert_images(**{**args, "paths": [Path(p) for p in args["paths"]]})
            case "edit":
                made = doc.edit(args["page"], args["action"], args["args"])
                return {**doc.describe(), "select": None, "made": made}
            case "replace":
                answers = doc.replace(**args, progress=self.progress)
                return {**doc.describe(), "select": None, "answers": answers}
            case "properties":
                doc.set_properties(**args)
            case "accessible":
                doc.make_accessible(**args)
            case "bookmarks":
                doc.set_outline(**args)
            case "attach":
                doc.attach(**args)
            case "detach":
                doc.detach(**args)
            case "flatten":
                doc.flatten()
            case "make_form":
                extra = {"made": doc.make_form()}
                select = extra["made"]["pages"][:1]
            case "mark":
                doc.mark(**args)
            case "crop":
                doc.crop(**args)
            case "resize":
                doc.resize(**args)
            case "repeat":
                doc.repeat(**args)
            case "turn":
                doc.turn(**args)
            case "clean":
                doc.clean(**args)
            case "ocr":
                doc.recognise(**args)
            case "undo":
                doc.undo()
            case "redo":
                doc.redo()
            case _:
                raise PdfError("unknown_op", "Unbekannte Anfrage.")
        return {**doc.describe(), "select": select, **extra}

    def _insert_session(self, doc: PdfDocument, own: str, at: int, source: str, pages: list[int]):
        other = self._doc(source)
        if source != own:
            return doc.insert_from(at, other.doc, pages)
        twin, _ = open_pdf(doc.copy.path, doc.password)  # a document cannot import from itself
        with twin:
            return doc.insert_from(at, twin, pages)

    # ------------------------------------------------------------ new files
    def extract(self, session: str, pages: list[int], path: str) -> dict:
        export.extract(self._doc(session), pages, Path(path))
        return {"path": path}

    def merge(self, items: list[dict], path: str) -> dict:
        return {"path": path, "count": export.merge(items, Path(path))}

    def create(self, path: str, size: list[float] | None = None, images: list[str] = ()) -> dict:
        return {"path": path, "count": export.create(Path(path), size, images)}

    def export_image(self, session: str, page: int, path: str, dpi: int) -> dict:
        export.picture(self._doc(session), page, Path(path), dpi)
        return {"path": path}

    def export_text(self, session: str, pages: list[int], path: str) -> dict:
        return {"path": path, "chars": export.plain_text(self._doc(session), pages, Path(path))}

    def export_word(self, session: str, pages: list[int], path: str) -> dict:
        doc = self._doc(session)
        return {"path": path, **export.word_file(doc, pages, Path(path), self.progress)}

    def qr_room(self, session: str, page: int) -> dict:
        """Whether a QR bill fits at the foot of the page."""
        return {"room": self._doc(session).qr_room(page)}

    def margins(self, session: str, page: int) -> dict:
        """White border around what is on a page."""
        return {"margins": page_layout.content_margins(self._page(session, page))}

    # ------------------------------------------------------------ text recognition
    def looks_scanned(self, session: str) -> dict:
        """Whether the first pages are pictures of text."""
        doc = self._doc(session).doc
        pages = range(min(3, doc.page_count))
        return {"scanned": all(text_layer.kind(doc, n)[0] == "scan" for n in pages)}

    def ocr_image(
        self, session: str, page: int | None = None, id: str = "", clip: list[float] | None = None
    ) -> tuple[dict, bytes]:
        """A page as the recogniser wants it. No picture if there is nothing to recognise."""
        if page is None:  # it may have moved since it was asked for
            xref = int(id.split(".")[0])
            doc = self._doc(session).doc
            page = next((n for n in range(doc.page_count) if doc.page_xref(n) == xref), -1)
        shown = self._page(session, page)
        whole = pymupdf.Rect(0, 0, *shown.rect.br)
        kind, native, pictures = text_layer.look(shown.parent, page)
        info = {"kind": kind, "native": native}
        if clip is None and kind in ("text", "blank"):
            return info, b""
        if clip is None and pictures and all(
            abs(pymupdf.Rect(p)) < 0.4 * abs(whole) for p in pictures
        ):  # fmt: skip
            return info | {"pictures": pictures}, b""  # to be asked for one by one, much sharper
        area = pymupdf.Rect(clip) & whole if clip else whole
        if area.is_empty:
            raise PdfError("bad_area", "Dieser Bereich liegt ausserhalb der Seite.")
        dpi = OCR_DPI
        if abs(area) < 0.4 * abs(whole):  # small print in a photo: as sharp as the picture is
            for i in shown.get_image_info():
                box = (pymupdf.Rect(i["bbox"]) * shown.rotation_matrix).normalize()
                if box.intersects(area) and box.width > 1:
                    side = i["width"] if shown.rotation % 180 == 0 else i["height"]
                    dpi = max(dpi, min(MAX_PICTURE_DPI, 72 * side / box.width))
        scale = min(dpi / 72, (MAX_OCR_PIXELS / max(1.0, abs(area))) ** 0.5)
        pix = shown.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, annots=False,
                               clip=area if clip else None)  # fmt: skip
        info |= {"w": pix.width, "h": pix.height, "stride": pix.stride,
                 "sx": area.width / pix.width, "sy": area.height / pix.height,
                 "x": area.x0, "y": area.y0}  # fmt: skip
        return info, pix.samples

    # ------------------------------------------------------------ reading
    def _doc(self, session: str) -> PdfDocument:
        doc = self._docs.get(session)
        if doc is None:
            raise PdfError("no_session", "Das Dokument ist nicht mehr geöffnet.")
        return doc

    def _page(self, session: str, page: int) -> pymupdf.Page:
        doc = self._doc(session).doc
        if not 0 <= page < doc.page_count:
            raise PdfError("bad_page", "Diese Seite gibt es nicht.")
        return doc[page]

    def outline(self, session: str) -> list[dict]:
        return self._doc(session).outline()

    def scan_check(self, session: str, page: int) -> dict:
        self._page(session, page)
        return scan_clean.examine(self._doc(session).doc, page)

    def tilt(self, session: str, page: int) -> dict:
        self._page(session, page)
        return {"angle": scan_clean.tilt(self._doc(session).doc, page)}

    def headings(self, session: str) -> list[dict]:
        return rebuild.headings(self._doc(session).doc)

    def attachments(self, session: str) -> list[dict]:
        return self._doc(session).attachments()

    def attachment_save(self, session: str, key: str, path: str) -> dict:
        self._doc(session).save_attachment(key, Path(path))
        return {"path": path}

    def comments(self, session: str) -> list[dict]:
        return annotations.overview(self._doc(session).doc)

    def search(self, session: str, query: str, pages: list[int], case: bool, words: bool):
        """Matches per page: ``[[page, [[rect, ...], ...]], ...]`` in page space."""
        out = []
        for n in pages:
            hay, raw = self._haystack(session, n, case)
            # Where the characters are is only worked out for pages with a match.
            if spans := hay.find(query, words=words):
                raw = raw or _raw_lines(self._page(session, n))
                out.append([n, _span_rects(raw, spans)])
        return out

    def _haystack(self, session: str, page: int, case: bool) -> tuple[Haystack, list | None]:
        """A page's searchable text, kept until the document changes: searching again, or for
        another word, then costs a fraction of reading the page. Read just now: with what
        ``_raw_lines`` gave, so that a page with a match is not read twice."""
        doc = self._doc(session)
        key = (session, doc.generation, page, case)
        if (hay := self._haystacks.get(key)) is not None:
            self._haystacks.move_to_end(key)
            return hay, None
        if any(k[0] == session and k[1] != doc.generation for k in self._haystacks):
            self._forget_haystacks(session)  # the document has changed since
        raw = _raw_lines(self._page(session, page))
        hay = Haystack([text for text, _ in raw], case)
        self._haystacks[key] = hay
        self._haystack_chars += hay.size
        while self._haystack_chars > HAYSTACK_CHARS and len(self._haystacks) > 1:
            _, old = self._haystacks.popitem(last=False)
            self._haystack_chars -= old.size
        return hay, raw

    def _forget_haystacks(self, session: str) -> None:
        for key in [k for k in self._haystacks if k[0] == session]:
            self._haystack_chars -= self._haystacks.pop(key).size

    def sensitive(self, session: str, query: str, kinds: list[str], case: bool, words: bool):
        """Where a text or personal data stands: ``[[page, [[rects], text], ...], ...]``."""
        out = []
        for n in range(self._doc(session).doc.page_count):
            text = PageText(self.text(session, n))
            spans = set(find(text, query, case=case, words=words)) if query.strip() else set()
            spans |= set(sensitive.find(text, kinds))
            if spans:
                out.append([n, [
                    [[_ink(r) for r in text.rects(a, b)], " ".join(text.text(a, b).split())]
                    for a, b in sorted(spans)
                ]])  # fmt: skip
        return out

    def page_words(self, session: str, pages: list[int]) -> list[dict]:
        """The words of pages, for the name finder: ``[{"page", "words", "spans"}, ...]``."""
        out = []
        for n in pages:
            found = sensitive.words(PageText(self.text(session, n)))
            out.append({"page": n, "words": [w for w, _, _ in found],
                        "spans": [[a, b] for _, a, b in found]})  # fmt: skip
        return out

    def passages(self, session: str, pages: list[int]) -> list:
        """The passages the search by meaning compares: ``[[page, [[text, [rects]], ...]], ...]``."""
        out = []
        for n in pages:
            text = PageText(self.text(session, n))
            out.append([n, [
                [" ".join(text.text(a, b).split()), [_ink(r) for r in text.rects(a, b)]]
                for a, b in passages.passages(text)
            ]])  # fmt: skip
        return out

    def spans_found(self, session: str, found: list) -> list:
        """Character spans ``[[page, [[a, b], ...]], ...]`` as :meth:`sensitive` gives places."""
        out = []
        for n, spans in found:
            text = PageText(self.text(session, n))
            out.append([n, [
                [[_ink(r) for r in text.rects(a, b)], " ".join(text.text(a, b).split())]
                for a, b in sorted(spans)
            ]])  # fmt: skip
        return out

    def properties(self, session: str) -> dict:
        return self._doc(session).properties()

    def e_invoice(self, session: str) -> dict:
        return self._doc(session).e_invoice()

    def accessibility(self, session: str) -> dict:
        return self._doc(session).accessibility()

    def share_check(self, session: str) -> dict:
        """What could go along by mistake, with how much personal data the pages show."""
        doc = self._doc(session)
        personal: dict[str, int] = {}
        for n in range(min(doc.doc.page_count, SHARE_CHECK_PAGES)):
            text = PageText(self.text(session, n))
            for kind in sensitive.KINDS:
                if count := len(sensitive.find(text, [kind])):
                    personal[kind] = personal.get(kind, 0) + count
        return {**doc.share_check(), "personal": personal}

    def clean_copy(self, session: str, path: str, chosen: list[str]) -> dict:
        self._display_list = None
        return self._doc(session).clean_copy(Path(path), chosen)

    def archive(self, session: str) -> dict:
        return self._doc(session).archive()

    def archive_copy(self, session: str, path: str) -> dict:
        return self._doc(session).archive_copy(Path(path))

    def sign(self, session: str, path: str, keys: str, options: dict) -> dict:
        return self._doc(session).sign(Path(path), Path(keys), options)

    def protect(self, session: str, path: str, values: dict | None) -> None:
        self._display_list = None
        self._doc(session).protect(Path(path), values)

    def optimise(self, session: str, level: str) -> dict:
        return self._doc(session).optimise(level)

    def optimise_look(self, session: str, level: str, page: int, scale: float, clip=None):
        """A page of the smaller version."""
        with self._doc(session).optimised(level) as doc:
            return self._pixels(doc[page].get_displaylist(), scale, clip)

    def optimise_save(self, session: str, level: str, path: str) -> None:
        self._doc(session).optimise_save(level, Path(path))

    def optimise_drop(self, session: str) -> None:
        self._doc(session).optimise_drop()

    def rebuild(self, session: str, options: dict) -> dict:
        return self._doc(session).rebuild(options, self.progress)

    def rebuild_look(self, session: str, page: int, scale: float, clip=None):
        """A page of the new PDF."""
        with self._doc(session).rebuilt() as doc:
            return self._pixels(doc[page].get_displaylist(), scale, clip)

    def rebuild_save(self, session: str, path: str) -> None:
        self._doc(session).rebuild_save(Path(path))

    def rebuild_drop(self, session: str) -> None:
        self._doc(session).rebuild_drop()

    def compare(self, a: str, b: str) -> list:
        """Which pages of two documents belong together."""
        return comparing.pages(self._doc(a).doc, self._doc(b).doc, self.progress)

    def compare_pair(self, a: str, b: str, pages: list[int]) -> list[dict]:
        return comparing.pair(self._page(a, pages[0]), self._page(b, pages[1]))

    def table(self, session: str, page: int, box: list[float]) -> dict:
        return tables.describe(self._page(session, page), box)

    def redaction(self, session: str) -> dict:
        """What is marked, and what else applying would remove."""
        return redaction.overview(self._doc(session).doc)

    def redact(self, session: str, path: str, keep: list[str] | None = None) -> dict:
        """``keep``: words the user chose to leave wherever they are not marked."""
        self._display_list = None
        return self._doc(session).redact(Path(path), self.progress, keep or [])

    def hits(self, session: str, query: str, pages: list[int], case: bool, words: bool):
        """Matches with what stands around them, for replacing them."""
        out = []
        for n in pages:
            text = PageText(self.text(session, n))
            found = []
            for start, end in find(text, query, case=case, words=words):
                x0, y0, _, y1 = text.chars[start].rect
                chars = text.chars
                new_line = start > 0 and chars[start - 1].line != chars[start].line
                ends = end < len(chars) and chars[end].line != chars[end - 1].line
                found.append({
                    "x": x0 + 0.1, "y": y1 - 0.25 * (y1 - y0), "text": text.text(start, end),
                    "before": " ".join(text.text(max(0, start - 40), start).split("\n")) + " " * new_line,
                    "after": " " * ends + " ".join(text.text(end, end + 40).split("\n")),
                    "rects": text.rects(start, end),
                })  # fmt: skip
            if found:
                out.append([n, found])
        return out

    def paragraph(self, session: str, page: int, x: float, y: float) -> dict:
        """The block of text at a point, for editing it."""
        self._page(session, page)
        try:
            return text_flow.describe(self._doc(session).doc, page, x, y)
        except EditRefused as exc:
            raise PdfError("refused", str(exc)) from exc

    def section(self, session: str, page: int, rect: list[float]) -> dict:
        """The text in a part of a page, for rewriting it freely."""
        self._page(session, page)
        try:
            return text_section.describe(self._doc(session).doc, page, rect)
        except EditRefused as exc:
            raise PdfError("refused", str(exc)) from exc

    def reading(self, session: str, page: int, blanks: bool = False) -> dict:
        """What reading a page needs: its text, links and comments.

        ``blanks``: on a page without form fields, the empty places to fill in instead.
        """
        fields = forms.listing(self._page(session, page))
        if blanks and not fields:
            fields = blank_places.find(self._page(session, page))
        return {
            "lines": self.text(session, page),
            "links": self.links(session, page),
            "annots": annotations.listing(self._page(session, page)),
            "fields": fields,
            "pictures": [list(i["bbox"]) for i in self._page(session, page).get_image_info()],
        }

    def corners(self, session: str, page: int) -> list[list[float]]:
        """Ends and corners of what is drawn on a page, in page space."""
        return blank_places.corners(self._page(session, page))

    def signatures(self, session: str) -> list[dict]:
        """The digital signatures and what checking them offline says."""
        doc = self._doc(session)
        return signatures.check(doc.doc, doc.copy.path)

    def scales(self, session: str, page: int) -> list[dict]:
        """The scales a plan states for areas of a page."""
        return viewports.scales(self._page(session, page))

    def contents(self, session: str, page: int) -> dict:
        """What can be selected and edited on a page."""
        self._page(session, page)
        return page_edit.describe(self._doc(session).doc, page)

    def preview(
        self, session: str, page: int, action: str, args: dict, scale: float, clip=None
    ) -> tuple[dict, bytes]:
        """The page as a change would make it look."""
        self._display_list = None
        with self._doc(session).trial(page, action, args) as (changed, made):
            info, data = self._pixels(changed.get_displaylist(), scale, clip)
        return {**info, "made": made}, data

    def links(self, session: str, page: int) -> list[dict]:
        """Links in page space. Anything but pages and web addresses is only marked, never run."""
        out = []
        for link in self._page(session, page).get_links():
            item: dict = {"r": [round(v, 2) for v in link["from"]]}
            if (
                link["kind"] in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED)
                and link.get("page", -1) >= 0
            ):
                item["page"] = link["page"]
                item["y"] = max(0.0, float(getattr(link.get("to"), "y", 0.0)))
            elif link["kind"] == pymupdf.LINK_URI:
                item["uri"] = link["uri"]
            out.append(item)
        return out

    def render(
        self, session: str, page: int, scale: float, clip: list[int] | None = None,
        once: bool = False,
    ):  # fmt: skip
        """Render ``clip`` (device pixels) of a page at ``scale`` device pixels per point.

        The page's display list is kept for the next tile. ``once``: nothing more of this page
        is coming (a thumbnail, a printed page), so the list of the page in view stays.
        """
        cached = self._display_list
        if cached and cached[:2] == (session, page):
            return self._pixels(cached[2], scale, clip)
        if once:
            return self._pixels(self._page(session, page), scale, clip)
        dl = self._page(session, page).get_displaylist()
        self._display_list = (session, page, dl)
        return self._pixels(dl, scale, clip)

    @staticmethod
    def _pixels(dl: pymupdf.DisplayList | pymupdf.Page, scale: float, clip: list[int] | None):
        rect = dl.rect
        area = clip or [0, 0, round(rect.width * scale), round(rect.height * scale)]
        if (area[2] - area[0]) * (area[3] - area[1]) > MAX_RENDER_PIXELS:
            raise PdfError("too_large", "Die Seite ist für diese Vergrösserung zu gross.")
        pix = dl.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale),
            alpha=False,
            clip=pymupdf.Rect(area) / scale + (rect.x0, rect.y0, rect.x0, rect.y0),
        )
        return {"w": pix.width, "h": pix.height, "stride": pix.stride}, pix.samples

    def text(self, session: str, page: int) -> list[dict]:
        return _lines(self._page(session, page))

    def search_file(
        self, query: str, case: bool = False, words: bool = False, path: str = "",
        session: str = "", start: int = 0, room: int = 0,
    ) -> dict:  # fmt: skip
        """Matches in a file or an open document, with a little text around each.

        At most SEARCH_PAGES pages from ``start`` per call, so that a thick file never keeps
        the worker busy for long: ``next`` is where to go on, None at the end. ``room`` is
        how many more hits are wanted (0: MAX_FILE_HITS); ``chars`` counts the text seen.
        """
        room = room or MAX_FILE_HITS
        if session:
            return _search_pages(self._doc(session).doc, query, case, words, start, room,
                                 lambda n: self._haystack(session, n, case)[0])  # fmt: skip
        try:
            doc = pymupdf.open(path)
        except Exception:
            return {"hits": [], "unreadable": True, "next": None, "chars": 0}
        with doc:
            if doc.needs_pass:
                return {"hits": [], "locked": True, "next": None, "chars": 0}
            return _search_pages(doc, query, case, words, start, room)


MAX_FILE_HITS = 50
SEARCH_PAGES = 100  # pages per search request: about 2 s for dense text
SNIPPET = 48  # characters before and after a match


def _lines(shown: pymupdf.Page) -> list[dict]:
    return [
        {"t": text, "r": [[round(v, 2) for v in c["bbox"]] for c in chars for _ in c["c"]]}
        for text, chars in _raw_lines(shown)
    ]


def _texts(shown: pymupdf.Page) -> list[str]:
    """The texts of ``_lines`` alone, character for character the same."""
    return [text for text, _ in _raw_lines(shown)]


def _raw_lines(shown: pymupdf.Page) -> list[tuple[str, list[dict]]]:
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
    blocks = shown.get_text("rawdict", flags=flags)["blocks"]
    symbols.mend(shown, [
        span["chars"] for b in blocks for ln in b.get("lines", ()) for span in ln["spans"]
    ])  # fmt: skip
    out = []
    for block in blocks:
        for line in block.get("lines", ()):
            chars = [c for span in line["spans"] for c in span["chars"]]
            out.append(("".join(c["c"] for c in chars).replace(symbols.UNKNOWN, "�"), chars))
    return out


def _span_rects(raw: list[tuple[str, list[dict]]], spans) -> list[list[tuple]]:
    """``PageText(_lines(...)).rects`` of each span, without rounding every character of the page:
    rounding keeps the order, so the smallest rounded value is the rounded smallest."""
    lines, first = [], 0
    for _, chars in raw:
        boxes = [c["bbox"] for c in chars for _ in c["c"]]
        if boxes:
            lines.append((first, boxes))
            first += len(boxes)
    out = []
    for start, end in spans:
        found = []
        for first, boxes in lines:
            part = boxes[max(0, start - first) : max(0, end - first)]
            if part:
                found.append((round(min(b[0] for b in part), 2), round(min(b[1] for b in part), 2),
                              round(max(b[2] for b in part), 2), round(max(b[3] for b in part), 2)))  # fmt: skip
        out.append(found)
    return out


def _search_pages(
    doc: pymupdf.Document, query: str, case: bool, words: bool, start: int = 0,
    room: int = MAX_FILE_HITS, haystack: Callable[[int], Haystack] | None = None,
) -> dict:  # fmt: skip
    hits, chars = [], 0
    end = min(doc.page_count, start + SEARCH_PAGES)
    for n in range(start, end):
        hay = haystack(n) if haystack else Haystack(_texts(doc[n]), case)
        chars += hay.size
        spans = hay.find(query, words=words)
        text = PageText(_lines(doc[n])) if spans else None
        for a, b in spans:
            before = " ".join(text.text(max(0, a - SNIPPET), a).split())
            after = " ".join(text.text(b, min(len(text.chars), b + SNIPPET)).split())
            hits.append({"page": n, "before": before, "match": " ".join(text.text(a, b).split()),
                         "after": after})  # fmt: skip
            if len(hits) >= room:
                return {"hits": hits, "more": True, "pages": doc.page_count, "next": None,
                        "chars": chars}  # fmt: skip
    return {"hits": hits, "pages": doc.page_count, "next": end if end < doc.page_count else None,
            "chars": chars}  # fmt: skip
