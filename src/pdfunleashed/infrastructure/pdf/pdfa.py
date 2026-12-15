"""Archive copies: PDF/A-2b, or PDF/A-3b when files are attached (ADR-0016).

An archive copy keeps every page as it looks. What PDF/A asks for is added: fonts embedded,
a colour profile that fixes what the colours mean, metadata that names the standard. What PDF/A
forbids and that cannot change the look is taken out: scripts, sounds and videos, actions that
start programs. What cannot be put right without changing the look stops the copy instead:
fonts that are not here to embed, print colours (CMYK) without a print profile, encryption.

The same survey serves three purposes: ``look`` says what would change, ``convert`` changes it in
a copy, and ``check`` runs it again on the written file, where nothing may be left to change.
These are our own checks of the rules for level B. They do not replace a validator like veraPDF.
"""

from __future__ import annotations

import contextlib
import datetime
import mimetypes
import re
import struct
from collections.abc import Iterator
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

from .errors import PdfError

MOST_OBJECTS = 500_000
_MIME = mimetypes.MimeTypes()  # Python's own table: the same on every computer
_REF = re.compile(r"(\d+) 0 R")
_FORBIDDEN_ACTIONS = {
    "Launch", "Sound", "Movie", "ResetForm", "ImportData", "Hide", "SetOCGState", "Rendition",
    "Trans", "GoTo3DView", "JavaScript",
}  # fmt: skip
_NAMED_ALLOWED = {"NextPage", "PrevPage", "FirstPage", "LastPage"}
_FORBIDDEN_ANNOTS = {"Sound", "Movie", "Screen", "3D", "RichMedia"}
_HIDING = 1 | 2 | 32 | 256  # Invisible, Hidden, NoView, ToggleNoView
_PRINT, _NO_ZOOM, _NO_ROTATE = 4, 8, 16
# Operators with their operands: three numbers set an RGB colour, four a CMYK colour.
_NUM = rb"[-+]?(?:\d+\.?\d*|\.\d+)"
_RGB_OP = re.compile(rb"(?:^|[\s\]>)])(?:" + _NUM + rb"\s+){3}(?:rg|RG)(?=[\s\[(/<%]|$)")
_CMYK_OP = re.compile(rb"(?:^|[\s\]>)])(?:" + _NUM + rb"\s+){4}[kK](?=[\s\[(/<%]|$)")
_CMYK_NAME = re.compile(rb"/(?:DeviceCMYK|CMYK)(?![A-Za-z0-9])")
_RGB_NAME = re.compile(rb"/(?:DeviceRGB|RGB)(?![A-Za-z0-9])")
_LZW_INLINE = re.compile(rb"/(?:LZWDecode|LZW)(?![A-Za-z0-9])")
_CS_USE = re.compile(rb"/([^\s/\[\]<>()]+)\s+(?:cs|CS)(?=[\s\[(/<%]|$)")
_TF_USE = re.compile(rb"/([^\s/\[\]<>()]+)\s+" + _NUM + rb"\s+Tf(?=[\s\[(/<%]|$)")
_ANNOT_CMYK = re.compile(r"/(?:C|IC)\s*\[\s*(?:[-+\d.]+\s+){3}[-+\d.]+\s*\]")
_ANNOT_RGB = re.compile(r"/(?:C|IC)\s*\[\s*(?:[-+\d.]+\s+){2}[-+\d.]+\s*\]")
SRGB = "sRGB IEC61966-2.1"

# The 14 standard fonts. Arial, Times New Roman and Courier New share their widths.
_FAMILIES = {
    "helvetica": "he", "arial": "he", "arialmt": "he",
    "times": "ti", "timesroman": "ti", "timesnewroman": "ti",
    "courier": "co", "couriernew": "co",
    "symbol": "symb", "zapfdingbats": "zadb",
}  # fmt: skip
_STYLES = (("mt", ""), ("ps", ""), ("regular", ""), ("roman", ""), ("bold", "b"),
           ("italic", "i"), ("oblique", "i"))  # fmt: skip
_CODES = {
    ("he", ""): "helv", ("he", "b"): "hebo", ("he", "i"): "heit", ("he", "bi"): "hebi",
    ("ti", ""): "tiro", ("ti", "b"): "tibo", ("ti", "i"): "tiit", ("ti", "bi"): "tibi",
    ("co", ""): "cour", ("co", "b"): "cobo", ("co", "i"): "coit", ("co", "bi"): "cobi",
    ("symb", ""): "symb", ("zadb", ""): "zadb",
}  # fmt: skip


# ------------------------------------------------------------------ looking
def look(doc: pymupdf.Document) -> dict:
    """What the file claims, what an archive copy would change, and what stands in its way."""
    survey = _Survey(doc, apply=False)
    survey.run()
    return {
        "claim": claim(doc),
        "part": survey.part,
        "blockers": survey.blockers,
        "changes": survey.changes,
    }


def claim(doc: pymupdf.Document) -> str | None:
    """The PDF/A part and level the file names in its metadata, e.g. ``2B``; None if none."""
    xmp = doc.get_xml_metadata() or ""
    part = re.search(r"pdfaid:part\s*(?:=\s*[\"']|>)\s*(\d)", xmp)
    level = re.search(r"pdfaid:conformance\s*(?:=\s*[\"']|>)\s*([ABUabu])", xmp)
    if not part:
        return None
    return part.group(1) + (level.group(1).upper() if level else "")


# ------------------------------------------------------------------ converting
def convert(doc: pymupdf.Document, tmp: Path) -> dict:
    """Write an archive copy of ``doc`` to ``tmp``. ``doc`` itself stays as it is."""
    work = pymupdf.open("pdf", doc.tobytes(garbage=0, clean=False))
    try:
        survey = _Survey(work, apply=False)
        survey.run()
        if survey.blockers:
            raise PdfError("pdfa_blocked", "Dieses PDF kann nicht als PDF/A gespeichert werden.")
        _Survey(work, apply=True).run()
        part = survey.part
        _metadata(work, part)
        _output_intent(work)
        catalog = work.pdf_catalog()
        version = work.xref_get_key(catalog, "Version")
        if version[0] == "name" and version[1] > "/1.7":
            _drop(work, catalog, "Version")
        work.save(tmp, garbage=3, deflate=True, clean=False, encryption=pymupdf.PDF_ENCRYPT_NONE)
    finally:
        work.close()
    with tmp.open("r+b") as f:  # PDF/A-2 and -3 are based on PDF 1.7.
        head = f.read(8)
        if head[:5] == b"%PDF-" and head[5:8] > b"1.7":
            f.seek(5)
            f.write(b"1.7")
    return {"part": part, "changes": survey.changes}


def check(original: pymupdf.Document, written: pymupdf.Document, part: int) -> None:
    """The copy must show the same pages with the same text, and pass our own PDF/A checks."""
    problem = PdfError("invalid", "Die PDF/A-Kopie hat die Prüfung nicht bestanden.")
    if written.is_repaired or written.is_encrypted or written.page_count != original.page_count:
        raise problem
    for a, b in zip(original, written, strict=True):
        if a.rect != b.rect or a.get_text() != b.get_text():
            raise problem
    if claim(written) != f"{part}B":
        raise problem
    survey = _Survey(written, apply=False)
    survey.run()
    if survey.blockers or survey.changes:
        raise problem
    if written.xref_get_key(-1, "ID")[0] == "null" or _intent(written) != 3:
        raise problem
    meta = _ref(written.xref_get_key(written.pdf_catalog(), "Metadata"))
    if not meta or written.xref_get_key(meta, "Filter")[0] != "null":
        raise problem


# ------------------------------------------------------------------ the survey
class _Survey:
    """Walks the file once; with ``apply`` it also puts right what it finds."""

    def __init__(self, doc: pymupdf.Document, apply: bool) -> None:
        self.doc, self.apply = doc, apply
        self.blockers: dict[str, list[str] | int] = {}
        self.changes: dict[str, list[str] | int] = {}
        self.part = 2

    def block(self, kind: str, name: str | None = None) -> None:
        self._add(self.blockers, kind, name)

    def change(self, kind: str, name: str | None = None) -> None:
        self._add(self.changes, kind, name)

    @staticmethod
    def _add(into: dict, kind: str, name: str | None) -> None:
        if name is None:
            into[kind] = int(into.get(kind, 0)) + 1
        elif name not in (names := into.setdefault(kind, [])):
            names.append(name)

    def run(self) -> None:
        doc = self.doc
        if doc.is_encrypted or doc.needs_pass or doc.xref_get_key(-1, "Encrypt")[0] != "null":
            self.block("encrypted")
            return
        if doc.get_sigflags() > 0:
            self.block("signed")
        catalog = doc.pdf_catalog()
        if doc.xref_get_key(catalog, "NeedsRendering") == ("bool", "true"):
            self.block("xfa")
        self._form(catalog)
        self._annotations()
        self._objects()
        self._colours()
        self._undefined_fonts()
        self._layers(catalog)
        self._attachments(catalog)

    # ---------------------------------------------------------- objects one by one
    def _xrefs(self) -> Iterator[int]:
        for xref in range(1, min(self.doc.xref_length(), MOST_OBJECTS)):
            try:
                keys = self.doc.xref_get_keys(xref)
            except RuntimeError:
                continue
            if keys:
                yield xref

    def _objects(self) -> None:
        doc = self.doc
        for xref in self._xrefs():
            keys = set(doc.xref_get_keys(xref))
            kind = _name(doc, xref, "Type")
            sub = _name(doc, xref, "Subtype")
            if "AA" in keys and doc.xref_get_key(xref, "AA")[0] != "null":
                self.change("actions")
                if self.apply:
                    _drop(doc, xref, "AA")
            for key in ("A", "OpenAction", "Next"):
                if key in keys and self._forbidden_action(xref, key):
                    self.change("actions")
                    if self.apply:
                        _drop(doc, xref, key)
            if kind == "Font" and sub in ("Type1", "MMType1", "TrueType", "Type0"):
                self._font(xref, sub)
            elif sub == "Image":
                self._image(xref, keys)
            elif sub in ("Form", "PS"):
                self._form_xobject(xref, keys, sub)
            if ("TR" in keys or "TR2" in keys) and not keys & {"BaseFont", "Subtype"}:
                tr2 = doc.xref_get_key(xref, "TR2")
                if "TR" in keys or tr2 != ("name", "/Default"):
                    self.block("transfer")
            if doc.xref_is_stream(xref):
                self._stream(xref, keys)
        if doc.xref_get_key(doc.pdf_catalog(), "Names/JavaScript")[0] != "null":
            self.change("actions")
            if self.apply:
                _drop(doc, doc.pdf_catalog(), "Names/JavaScript")

    def _forbidden_action(self, xref: int, key: str) -> bool:
        kind, value = self.doc.xref_get_key(xref, key)
        if kind == "xref":
            value = self.doc.xref_object(int(value.split()[0]), compressed=True)
        elif kind != "dict":
            return False
        for s in re.findall(r"/S\s*/([A-Za-z0-9]+)", value):
            if s in _FORBIDDEN_ACTIONS:
                return True
            if s == "Named":
                named = re.search(r"/N\s*/([A-Za-z0-9]+)", value)
                if not named or named.group(1) not in _NAMED_ALLOWED:
                    return True
        return False

    def _image(self, xref: int, keys: set[str]) -> None:
        doc = self.doc
        if doc.xref_get_key(xref, "Interpolate") == ("bool", "true"):
            self.change("images")
            if self.apply:
                doc.xref_set_key(xref, "Interpolate", "false")
        for key in ("Alternates", "OPI"):
            if key in keys:
                self.change("images")
                if self.apply:
                    _drop(doc, xref, key)

    def _form_xobject(self, xref: int, keys: set[str], sub: str) -> None:
        if sub == "PS" or _name(self.doc, xref, "Subtype2") == "PS":
            self.block("postscript")
            return
        for key in ("PS", "OPI", "Ref"):
            if key in keys:
                self.change("images")
                if self.apply:
                    _drop(self.doc, xref, key)

    def _stream(self, xref: int, keys: set[str]) -> None:
        doc = self.doc
        if keys & {"F", "FFilter", "FDecodeParms"} and "Length" in keys:
            self.block("external")
            return
        kind, value = doc.xref_get_key(xref, "Filter")
        if "LZW" not in value and "Crypt" not in value:
            return
        if kind != "name" or "Crypt" in value:
            self.block("filters")
            return
        self.change("lzw")
        if self.apply:
            data = doc.xref_stream(xref)
            doc.update_stream(xref, data, compress=True)
            _drop(doc, xref, "DecodeParms")

    # ---------------------------------------------------------- fonts
    def _font(self, xref: int, sub: str) -> None:
        doc = self.doc
        base = doc.xref_get_key(xref, "BaseFont")[1].lstrip("/") or "?"
        shown = re.sub(r"^[A-Z]{6}\+", "", base).replace("#20", " ")
        if sub == "Type0":
            descendants = _resolved(doc, xref, "DescendantFonts")
            for d in _REF.findall(descendants):
                cid = int(d)
                if not _embedded(doc, cid):
                    self.block("fonts", shown)
                elif _name(doc, cid, "Subtype") == "CIDFontType2" and (
                    doc.xref_get_key(cid, "CIDToGIDMap")[0] == "null"
                ):
                    self.change("fonts_fixed")
                    if self.apply:
                        doc.xref_set_key(cid, "CIDToGIDMap", "/Identity")
            if not descendants.strip("[] "):
                self.block("fonts", shown)
            return
        if _embedded(doc, xref):
            return
        code = standard_font(base)
        if code is None:
            self.block("fonts", shown)
            return
        symbolic = code in ("symb", "zadb")
        encoding = None if symbolic else _encoding(doc, xref)
        widths = _program_widths(code, encoding)
        if not _same_widths(doc, xref, widths):
            self.block("fonts", shown)
            return
        self.change("fonts", shown)
        if self.apply:
            _embed(doc, xref, code, base, widths, symbolic)

    # ---------------------------------------------------------- annotations and forms
    def _annotations(self) -> None:
        doc = self.doc
        for page in doc:
            for xref, _kind, _id in list(page.annot_xrefs()):
                sub = _name(doc, xref, "Subtype")
                if sub in _FORBIDDEN_ANNOTS:
                    self.change("media")
                    if self.apply:
                        _drop_annot(doc, page.xref, xref)
                    continue
                if sub == "Popup":
                    continue
                flags = _int(doc.xref_get_key(xref, "F"))
                if flags & _HIDING:
                    if sub == "Widget":
                        self.block("hidden_fields")
                        continue
                    self.change("hidden")
                    if self.apply:
                        _drop_annot(doc, page.xref, xref)
                    continue
                want = flags | _PRINT
                if sub == "Text":
                    want |= _NO_ZOOM | _NO_ROTATE
                if want != flags or doc.xref_get_key(xref, "F")[0] == "null":
                    self.change("annotations")
                    if self.apply:
                        doc.xref_set_key(xref, "F", str(want))
                self._appearance(page, xref, sub)

    def _appearance(self, page: pymupdf.Page, xref: int, sub: str) -> None:
        doc = self.doc
        if sub == "Link" or _flat(doc, xref):
            return
        if doc.xref_get_key(xref, "AP/N")[0] == "null":
            self.change("annotations")
            if self.apply:
                # What is still missing then, the check of the written file finds.
                with contextlib.suppress(RuntimeError, ValueError, AttributeError):
                    (page.load_widget if sub == "Widget" else page.load_annot)(xref).update()
        for key in ("D", "R"):
            if doc.xref_get_key(xref, f"AP/{key}")[0] != "null":
                self.change("annotations")
                if self.apply:
                    _drop(doc, xref, f"AP/{key}")

    def _form(self, catalog: int) -> None:
        doc = self.doc
        if doc.xref_get_key(catalog, "AcroForm/XFA")[0] != "null":
            if doc.xref_get_key(catalog, "AcroForm/Fields")[1].strip("[] ") == "":
                self.block("xfa")
            else:
                self.change("form")
                if self.apply:
                    _drop(doc, catalog, "AcroForm/XFA")
        if doc.xref_get_key(catalog, "AcroForm/NeedAppearances") == ("bool", "true"):
            self.change("form")
            if self.apply:
                # Fields without a look get one below; the others keep the one they have.
                _drop(doc, catalog, "AcroForm/NeedAppearances")

    # ---------------------------------------------------------- colours
    def _colours(self) -> None:
        """Device colours need a matching profile; this copy brings sRGB unless one is there.

        Only colours that are used count: many programs list every colour space in the
        resources, whether a page draws with it or not.
        """
        doc = self.doc
        used: set[str] = set()
        seen = {"rgb": False, "cmyk": False}

        def drawn(data: bytes) -> None:
            seen["cmyk"] |= bool(_CMYK_OP.search(data) or _CMYK_NAME.search(data))
            seen["rgb"] |= bool(_RGB_OP.search(data) or _RGB_NAME.search(data))
            used.update(n.decode("latin-1") for n in _CS_USE.findall(data))
            if _LZW_INLINE.search(data):
                self.block("filters")

        def space(text: str) -> None:
            seen["cmyk"] |= "/DeviceCMYK" in text
            seen["rgb"] |= "/DeviceRGB" in text

        for page in doc:
            for xref in page.get_contents():
                drawn(doc.xref_stream(xref) or b"")
        xrefs = list(self._xrefs())
        for xref in xrefs:
            if doc.xref_is_stream(xref) and _is_content(doc, xref):
                with contextlib.suppress(RuntimeError):
                    drawn(doc.xref_stream(xref) or b"")
        for xref in xrefs:
            kind, value = doc.xref_get_key(xref, "ColorSpace")
            if kind == "dict":  # resources: name -> colour space
                items = _items("[" + value.strip()[2:-2] + "]")
                for name, entry in zip(items[::2], items[1::2], strict=False):
                    if name[1:] in used:
                        space(_deref(doc, entry))
            elif kind != "null":  # images and shadings
                space(_deref(doc, value))
            cs = doc.xref_get_key(xref, "CS")
            if cs[0] != "null" and _name(doc, xref, "S") == "Transparency":
                space(_deref(doc, cs[1]))
            if _name(doc, xref, "Type") == "Annot" or "Rect" in doc.xref_get_keys(xref):
                text = doc.xref_object(xref, compressed=True)
                seen["cmyk"] |= bool(_ANNOT_CMYK.search(text))
                seen["rgb"] |= bool(_ANNOT_RGB.search(text))
            if (group := doc.xref_get_key(xref, "Group/CS"))[0] != "null":
                space(_deref(doc, group[1]))
        rgb, cmyk = seen["rgb"], seen["cmyk"]
        have = _intent(doc)
        if have is None:
            self.change("colours")
            have = 3
        if (have == 3 and cmyk) or (have == 1 and (cmyk or rgb)):
            self.block("cmyk")
        elif have == 4 and rgb:
            self.block("rgb")

    def _undefined_fonts(self) -> None:
        """Text drawn in a font its resources do not name has no font a reader could check.

        Viewers fall back to a font of their own; PDF/A wants every font in the file.
        """
        doc = self.doc
        for page in doc:
            named = {f[4] for f in page.get_fonts(full=True) if f[6] == 0}
            for xref in page.get_contents():
                for name in _TF_USE.findall(doc.xref_stream(xref) or b""):
                    if name.decode("latin-1") not in named:
                        self.block("fonts", name.decode("latin-1"))
        for xref in self._xrefs():
            if not (doc.xref_is_stream(xref) and _is_content(doc, xref)):
                continue
            if doc.xref_get_key(xref, "Resources")[0] == "null":
                continue  # older files: the page's resources apply
            fonts = doc.xref_get_key(xref, "Resources/Font")
            named = set()
            if fonts[0] == "dict":
                named = {n[1:] for n in _items("[" + fonts[1].strip()[2:-2] + "]")[::2]}
            elif fonts[0] == "xref" and (ref := _ref(fonts)):
                inner = doc.xref_object(ref, compressed=True).strip()
                named = {n[1:] for n in _items("[" + inner[2:-2] + "]")[::2]}
            with contextlib.suppress(RuntimeError):
                for name in _TF_USE.findall(doc.xref_stream(xref) or b""):
                    if name.decode("latin-1") not in named:
                        self.block("fonts", name.decode("latin-1"))

    # ---------------------------------------------------------- layers and attachments
    def _layers(self, catalog: int) -> None:
        doc = self.doc
        if doc.xref_get_key(catalog, "OCProperties")[0] == "null":
            return
        if doc.xref_get_key(catalog, "OCProperties/D/Name")[0] == "null":
            self.change("layers")
            if self.apply:
                doc.xref_set_key(catalog, "OCProperties/D/Name", "(Standard)")
        if doc.xref_get_key(catalog, "OCProperties/D/AS")[0] != "null":
            self.change("layers")
            if self.apply:
                _drop(doc, catalog, "OCProperties/D/AS")
        kind, value = doc.xref_get_key(catalog, "OCProperties/Configs")
        if kind == "xref":
            value = doc.xref_object(int(value.split()[0]), compressed=True)
        configs = [int(x) for x in _REF.findall(value)]
        direct = "<<" in value
        bad = direct or any(
            doc.xref_get_key(c, "Name")[0] == "null" or doc.xref_get_key(c, "AS")[0] != "null"
            for c in configs
        )
        if kind != "null" and bad:  # Other ways to show the layers; the usual one stays.
            self.change("layers")
            if self.apply:
                _drop(doc, catalog, "OCProperties/Configs")

    def _attachments(self, catalog: int) -> None:
        doc = self.doc
        if not doc.embfile_count() and not any("EF" in doc.xref_get_keys(x) for x in self._xrefs()):
            return
        self.part = 3
        # Each file needs its own object, so the catalog can name it in /AF.
        for holder, key in _name_arrays(doc, catalog):
            items = _items(_resolved(doc, holder, key))
            if any(item.startswith("<<") for item in items):
                self.change("attachments")
                if self.apply:
                    _set(doc, holder, key, "[" + " ".join(_indirect(doc, i) for i in items) + "]")
        for page in doc:
            for xref, kind, _id in page.annot_xrefs():
                if kind == pymupdf.PDF_ANNOT_FILE_ATTACHMENT and (
                    doc.xref_get_key(xref, "FS")[0] == "dict"
                ):
                    self.change("attachments")
                    if self.apply:
                        doc.xref_set_key(
                            xref, "FS", _indirect(doc, doc.xref_get_key(xref, "FS")[1])
                        )
        specs = [x for x in self._xrefs() if "EF" in doc.xref_get_keys(x)]
        listed = set(_REF.findall(_resolved(doc, catalog, "AF")))
        for spec in specs:
            changed = False
            if doc.xref_get_key(spec, "AFRelationship")[0] == "null":
                changed = True
                if self.apply:
                    doc.xref_set_key(spec, "AFRelationship", "/Unspecified")
            name = _text(doc, spec, "UF") or _text(doc, spec, "F")
            if not _text(doc, spec, "UF") or not _text(doc, spec, "F"):
                changed = True
                if self.apply:
                    value = pymupdf.get_pdf_str(name or "Anhang")
                    doc.xref_set_key(spec, "F", value)
                    doc.xref_set_key(spec, "UF", value)
            stream = _ref(doc.xref_get_key(spec, "EF/F"))
            if stream and doc.xref_get_key(stream, "Subtype")[0] == "null":
                changed = True
                if self.apply:
                    mime = _MIME.guess_type(name or "")[0] or "application/octet-stream"
                    doc.xref_set_key(stream, "Subtype", _pdf_name(mime))
            if str(spec) not in listed:
                changed = True
                if self.apply:
                    listed.add(str(spec))
                    refs = " ".join(f"{x} 0 R" for x in sorted(listed, key=int))
                    doc.xref_set_key(catalog, "AF", f"[{refs}]")
            if changed:
                self.change("attachments")


# ------------------------------------------------------------------ fonts
def standard_font(base: str) -> str | None:
    """The MuPDF code of the standard font with the same widths as ``base``, or None."""
    name = re.sub(r"^[A-Z]{6}\+", "", base.lstrip("/"))
    name = re.sub(r"[\s_,\-]|#20", "", name.lower())
    style = ""
    changed = True
    while changed and name not in _FAMILIES:
        changed = False
        for word, mark in _STYLES:
            if name.endswith(word) and name[: -len(word)]:
                name, style, changed = name[: -len(word)], style + mark, True
                break
    family = _FAMILIES.get(name)
    if family is None:
        return None
    style = ("b" if "b" in style else "") + ("i" if "i" in style else "")
    return _CODES.get((family, style))


def _embedded(doc: pymupdf.Document, font: int) -> bool:
    return any(
        doc.xref_get_key(font, f"FontDescriptor/{k}")[0] != "null"
        for k in ("FontFile", "FontFile2", "FontFile3")
    )


def _encoding(doc: pymupdf.Document, font: int) -> str | None:
    kind, value = doc.xref_get_key(font, "Encoding")
    if kind == "xref":
        return doc.xref_object(int(value.split()[0]), compressed=True)
    return None if kind == "null" else value


_WIDTHS: dict[tuple[str, str | None], list[int]] = {}


def _program_widths(code: str, encoding: str | None) -> list[int]:
    """The widths of character codes 0 to 255 as the embedded font program draws them."""
    key = (code, encoding)
    if key not in _WIDTHS:
        scratch = pymupdf.open()
        try:
            program = scratch.get_new_xref()
            scratch.update_object(program, "<< /Subtype /Type1C >>")
            scratch.update_stream(program, pymupdf.Font(code).buffer)
            desc = scratch.get_new_xref()
            scratch.update_object(desc, f"<< /Type /FontDescriptor /FontFile3 {program} 0 R >>")
            font = scratch.get_new_xref()
            enc = f"/Encoding {encoding}" if encoding else ""
            scratch.update_object(font, f"<< /Type /Font /Subtype /Type1 /BaseFont /X {enc} "
                                        f"/FontDescriptor {desc} 0 R >>")  # fmt: skip
            m = pymupdf.mupdf
            pdf = m.pdf_document_from_fz_document(scratch.this)
            obj = m.pdf_new_indirect(pdf, font, 0)
            loaded = m.ll_pdf_load_font(pdf.m_internal, m.PdfObj().m_internal, obj.m_internal)
            try:
                _WIDTHS[key] = [m.ll_pdf_lookup_hmtx(loaded, c).w for c in range(256)]
            finally:
                m.ll_pdf_drop_font(loaded)
        finally:
            scratch.close()
    return _WIDTHS[key]


def _same_widths(doc: pymupdf.Document, font: int, widths: list[int]) -> bool:
    """Widths the file gives must match the font program, or the text would move."""
    given = _resolved(doc, font, "Widths")
    if not given.strip("[] "):
        return True
    first = _int(doc.xref_get_key(font, "FirstChar"))
    try:
        values = [float(v) for v in given.strip("[] ").split()]
    except ValueError:
        return False
    for n, value in enumerate(values):
        code = first + n
        if 0 <= code < 256 and value and abs(value - widths[code]) > 1:
            return False
    return True


def _embed(doc: pymupdf.Document, font: int, code: str, base: str, widths: list[int],
           symbolic: bool) -> None:  # fmt: skip
    program = pymupdf.Font(code)
    stream = doc.get_new_xref()
    doc.update_object(stream, "<< /Subtype /Type1C >>")
    doc.update_stream(stream, program.buffer)
    bold, italic = code[2:] in ("bo", "bi"), code[2:] in ("it", "bi")
    flags = 4 if symbolic else 32
    flags |= 64 if italic else 0
    box = program.bbox
    desc = doc.get_new_xref()
    doc.update_object(desc, (
        f"<< /Type /FontDescriptor /FontName /{base} /Flags {flags} "
        f"/FontBBox [{round(box.x0 * 1000)} {round(box.y0 * 1000)} {round(box.x1 * 1000)} "
        f"{round(box.y1 * 1000)}] /ItalicAngle {-12 if italic else 0} "
        f"/Ascent {round(program.ascender * 1000)} /Descent {round(program.descender * 1000)} "
        f"/CapHeight {700 if not symbolic else round(box.y1 * 1000)} "
        f"/StemV {120 if bold else 80} /FontFile3 {stream} 0 R >>"
    ))  # fmt: skip
    if _name(doc, font, "Subtype") == "TrueType":
        doc.xref_set_key(font, "Subtype", "/Type1")
    if symbolic:  # The font's own encoding is what was shown so far; the text reads as before.
        codec = _CODECS.get(doc.xref_get_key(font, "Encoding")[1])
        if codec and doc.xref_get_key(font, "ToUnicode")[0] == "null":
            cmap = doc.get_new_xref()
            doc.update_object(cmap, "<< >>")
            doc.update_stream(cmap, _to_unicode(codec))
            doc.xref_set_key(font, "ToUnicode", f"{cmap} 0 R")
        _drop(doc, font, "Encoding")
    doc.xref_set_key(font, "FontDescriptor", f"{desc} 0 R")
    doc.xref_set_key(font, "FirstChar", "0")
    doc.xref_set_key(font, "LastChar", "255")
    doc.xref_set_key(font, "Widths", "[" + " ".join(str(w) for w in widths) + "]")


_CODECS = {"/WinAnsiEncoding": "cp1252", "/MacRomanEncoding": "mac_roman",
           "/StandardEncoding": "ascii"}  # fmt: skip


def _to_unicode(codec: str) -> bytes:
    """A ToUnicode map that reads each code as the named encoding does."""
    pairs = []
    for code in range(32, 256):
        try:
            char = bytes([code]).decode(codec)
        except UnicodeDecodeError:
            continue
        pairs.append(f"<{code:02X}> <{ord(char):04X}>")
    blocks = []
    for n in range(0, len(pairs), 100):
        chunk = pairs[n : n + 100]
        blocks.append(f"{len(chunk)} beginbfchar\n" + "\n".join(chunk) + "\nendbfchar")
    return "\n".join([
        "/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
        "1 begincodespacerange", "<00> <FF>", "endcodespacerange", *blocks,
        "endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end", "",
    ]).encode("ascii")  # fmt: skip


# ------------------------------------------------------------------ metadata and colour
def _metadata(doc: pymupdf.Document, part: int) -> None:
    """Info and XMP say the same; XMP names the standard and stays uncompressed."""
    meta = doc.metadata or {}
    now = datetime.datetime.now().astimezone().replace(microsecond=0)
    created = _parse_date(meta.get("creationDate") or "") or _from_datetime(now)
    modified = _from_datetime(now)
    values = {
        "Title": (meta.get("title") or "").strip(),
        "Author": (meta.get("author") or "").strip(),
        "Subject": (meta.get("subject") or "").strip(),
        "Keywords": (meta.get("keywords") or "").strip(),
        "Creator": (meta.get("creator") or "").strip(),
        "Producer": "PDF Unleashed",
    }
    info = _ref(doc.xref_get_key(-1, "Info"))
    if not info:
        doc.set_metadata({"producer": "PDF Unleashed"})
        info = _ref(doc.xref_get_key(-1, "Info"))
    assert info
    for key, value in values.items():
        if value:
            doc.xref_set_key(info, key, pymupdf.get_pdf_str(value))
        else:
            _drop(doc, info, key)
    doc.xref_set_key(info, "CreationDate", pymupdf.get_pdf_str(created[0]))
    doc.xref_set_key(info, "ModDate", pymupdf.get_pdf_str(modified[0]))
    trapped = doc.xref_get_key(info, "Trapped")
    lines = [f"<pdfaid:part>{part}</pdfaid:part>", "<pdfaid:conformance>B</pdfaid:conformance>",
             "<dc:format>application/pdf</dc:format>"]  # fmt: skip
    if values["Title"]:
        lines.append(_alt("dc:title", values["Title"]))
    if values["Author"]:
        lines.append(f"<dc:creator><rdf:Seq><rdf:li>{escape(values['Author'])}</rdf:li>"
                     "</rdf:Seq></dc:creator>")  # fmt: skip
    if values["Subject"]:
        lines.append(_alt("dc:description", values["Subject"]))
    if values["Keywords"]:
        lines.append(f"<pdf:Keywords>{escape(values['Keywords'])}</pdf:Keywords>")
    if values["Creator"]:
        lines.append(f"<xmp:CreatorTool>{escape(values['Creator'])}</xmp:CreatorTool>")
    lines.append(f"<pdf:Producer>{escape(values['Producer'])}</pdf:Producer>")
    lines.append(f"<xmp:CreateDate>{created[1]}</xmp:CreateDate>")
    lines.append(f"<xmp:ModifyDate>{modified[1]}</xmp:ModifyDate>")
    lines.append(f"<xmp:MetadataDate>{modified[1]}</xmp:MetadataDate>")
    if trapped[0] != "null":
        # veraPDF counts pdf:Trapped as no predefined PDF/A-2 property; it only advises printers.
        _drop(doc, info, "Trapped")
    body = "\n    ".join(lines)
    xmp = (
        '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmlns:pdf="http://ns.adobe.com/pdf/1.3/">\n'
        f"    {body}\n"
        "  </rdf:Description>\n"
        " </rdf:RDF>\n"
        "</x:xmpmeta>\n"
        '<?xpacket end="w"?>'
    )
    doc.set_xml_metadata(xmp)
    stream = _ref(doc.xref_get_key(doc.pdf_catalog(), "Metadata"))
    assert stream
    doc.update_stream(stream, xmp.encode("utf-8"), compress=False)
    for key in ("Filter", "DecodeParms"):
        _drop(doc, stream, key)
    doc.xref_set_key(stream, "Type", "/Metadata")
    doc.xref_set_key(stream, "Subtype", "/XML")


def _alt(tag: str, value: str) -> str:
    return (f'<{tag}><rdf:Alt><rdf:li xml:lang="x-default">{escape(value)}</rdf:li>'
            f"</rdf:Alt></{tag}>")  # fmt: skip


_DATE = re.compile(
    r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:([Zz])|([+-])(\d{2})'?(\d{2})?'?)?"
)


def _parse_date(text: str) -> tuple[str, str] | None:
    """A PDF date as Info and XMP write it, both meaning the same moment."""
    m = _DATE.match(text.strip())
    if not m:
        return None
    y, mo, d, h, mi, s = (m.group(1), m.group(2) or "01", m.group(3) or "01",
                          m.group(4) or "00", m.group(5) or "00", m.group(6) or "00")  # fmt: skip
    try:
        datetime.datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
    except ValueError:
        return None
    pdf, iso = f"D:{y}{mo}{d}{h}{mi}{s}", f"{y}-{mo}-{d}T{h}:{mi}:{s}"
    if m.group(7):
        pdf, iso = pdf + "Z", iso + "Z"
    elif m.group(8):
        oh, om = m.group(9), m.group(10) or "00"
        pdf, iso = pdf + f"{m.group(8)}{oh}'{om}'", iso + f"{m.group(8)}{oh}:{om}"
    return pdf, iso


def _from_datetime(moment: datetime.datetime) -> tuple[str, str]:
    offset = moment.strftime("%z") or "+0000"
    text = moment.strftime("D:%Y%m%d%H%M%S") + f"{offset[0]}{offset[1:3]}'{offset[3:5]}'"
    parsed = _parse_date(text)
    assert parsed
    return parsed


def _intent(doc: pymupdf.Document) -> int | None:
    """Colour components of the PDF/A output intent's profile, or None without one."""
    for intent in _intents(doc):
        if _name(doc, intent, "S") == "GTS_PDFA1":
            profile = _ref(doc.xref_get_key(intent, "DestOutputProfile"))
            return _int(doc.xref_get_key(profile, "N")) if profile else None
    return None


def _intents(doc: pymupdf.Document) -> list[int]:
    return [int(x) for x in _REF.findall(_resolved(doc, doc.pdf_catalog(), "OutputIntents"))]


def _output_intent(doc: pymupdf.Document) -> None:
    catalog = doc.pdf_catalog()
    for intent in _intents(doc):
        if _name(doc, intent, "S") == "GTS_PDFA1" and _ref(
            doc.xref_get_key(intent, "DestOutputProfile")
        ):
            doc.xref_set_key(catalog, "OutputIntents", f"[{intent} 0 R]")
            return
    profile = doc.get_new_xref()
    doc.update_object(profile, "<< /N 3 >>")
    doc.update_stream(profile, srgb_profile())
    intent = doc.get_new_xref()
    doc.update_object(intent, (
        f"<< /Type /OutputIntent /S /GTS_PDFA1 /OutputConditionIdentifier ({SRGB}) "
        f"/Info ({SRGB}) /RegistryName (http://www.color.org) /DestOutputProfile {profile} 0 R >>"
    ))  # fmt: skip
    doc.xref_set_key(catalog, "OutputIntents", f"[{intent} 0 R]")


def srgb_profile() -> bytes:
    """An ICC version 2 display profile for sRGB, made here so no third-party file is needed."""

    def fixed(v: float) -> bytes:
        return struct.pack(">i", round(v * 65536))

    def xyz(x: float, y: float, z: float) -> bytes:
        return b"XYZ \0\0\0\0" + fixed(x) + fixed(y) + fixed(z)

    text = b"sRGB IEC61966-2.1 (PDF Unleashed)"
    desc = (b"desc\0\0\0\0" + struct.pack(">I", len(text) + 1) + text + b"\0"
            + struct.pack(">II", 0, 0) + struct.pack(">HB", 0, 0) + b"\0" * 67)  # fmt: skip
    cprt = b"text\0\0\0\0" + b"No copyright, use freely.\0"
    curve = []
    for i in range(1024):
        v = i / 1023
        linear = v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        curve.append(round(linear * 65535))
    trc = b"curv\0\0\0\0" + struct.pack(">I", len(curve)) + struct.pack(f">{len(curve)}H", *curve)
    tags = [
        (b"desc", desc), (b"cprt", cprt), (b"wtpt", xyz(0.9642, 1.0, 0.8249)),
        (b"rXYZ", xyz(0.4360747, 0.2225045, 0.0139322)),
        (b"gXYZ", xyz(0.3850649, 0.7168786, 0.0971045)),
        (b"bXYZ", xyz(0.1430804, 0.0606169, 0.7141733)),
        (b"rTRC", trc), (b"gTRC", trc), (b"bTRC", trc),
    ]  # fmt: skip
    offset = 128 + 4 + 12 * len(tags)
    table, data, placed = b"", b"", {}
    for sig, body in tags:
        if body not in placed:
            placed[body] = offset + len(data)
            data += body + b"\0" * (-len(body) % 4)
        table += sig + struct.pack(">II", placed[body], len(body))
    size = offset + len(data)
    header = (
        struct.pack(">I", size) + b"\0\0\0\0" + struct.pack(">I", 0x02100000)
        + b"mntrRGB XYZ " + struct.pack(">6H", 2026, 1, 1, 0, 0, 0) + b"acsp"
        + b"\0" * 28 + fixed(0.9642) + fixed(1.0) + fixed(0.8249) + b"\0" * 48
    )  # fmt: skip
    assert len(header) == 128
    return header + struct.pack(">I", len(tags)) + table + data


# ------------------------------------------------------------------ small helpers
def _ref(item: tuple[str, str]) -> int | None:
    return int(item[1].split()[0]) if item[0] == "xref" else None


def _name(doc: pymupdf.Document, xref: int, key: str) -> str:
    kind, value = doc.xref_get_key(xref, key)
    return value[1:] if kind == "name" else ""


def _int(item: tuple[str, str]) -> int:
    try:
        return int(float(item[1])) if item[0] in ("int", "float") else 0
    except ValueError:
        return 0


def _text(doc: pymupdf.Document, xref: int, key: str) -> str:
    kind, value = doc.xref_get_key(xref, key)
    return value if kind == "string" else ""


def _resolved(doc: pymupdf.Document, xref: int, key: str) -> str:
    kind, value = doc.xref_get_key(xref, key)
    if kind == "xref":
        return doc.xref_object(int(value.split()[0]), compressed=True)
    return "" if kind == "null" else value


def _name_arrays(doc: pymupdf.Document, catalog: int) -> Iterator[tuple[int, str]]:
    """Where the name tree of attached files keeps its entries: (object, key) pairs."""
    root = doc.xref_get_key(catalog, "Names/EmbeddedFiles")
    if root[0] == "null":
        return
    todo = [(catalog, "Names/EmbeddedFiles/")] if root[0] == "dict" else []
    if ref := _ref(root):
        todo.append((ref, ""))
    seen: set[int] = set()
    while todo:
        holder, prefix = todo.pop()
        if doc.xref_get_key(holder, prefix + "Names")[0] != "null":
            yield holder, prefix + "Names"
        for kid in map(int, _REF.findall(_resolved(doc, holder, prefix + "Kids"))):
            if kid not in seen and len(seen) < MOST_OBJECTS:
                seen.add(kid)
                todo.append((kid, ""))


def _items(array: str) -> list[str]:
    """The top-level items of a PDF array, written as text; ``12 0 R`` is one item."""
    body = array.strip()[1:-1] if array.strip().startswith("[") else ""
    tokens, i = [], 0
    while i < len(body):
        if body[i].isspace():
            i += 1
            continue
        end = _skip(body, i)
        tokens.append(body[i:end])
        i = end
    items: list[str] = []
    for token in tokens:
        if token == "R" and len(items) >= 2 and items[-1].isdigit() and items[-2].isdigit():
            items[-2:] = [f"{items[-2]} {items[-1]} R"]
        else:
            items.append(token)
    return items


_DELIMITERS = "()<>[]{}/%"


def _skip(text: str, i: int) -> int:
    """Where the object that starts at ``i`` ends."""
    c = text[i]
    if c == "(":
        depth = 0
        while i < len(text):
            if text[i] == "\\":
                i += 2
                continue
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
            if not depth:
                return i
        return i
    if text.startswith("<<", i) or c == "[":
        opening, closing = ("<<", ">>") if c == "<" else ("[", "]")
        depth = 0
        while i < len(text):
            if text.startswith(opening, i):
                depth, i = depth + 1, i + len(opening)
            elif text.startswith(closing, i):
                depth, i = depth - 1, i + len(closing)
                if not depth:
                    return i
            elif text[i] in "(<[" and not text.startswith(opening, i):
                i = _skip(text, i)
            else:
                i += 1
        return i
    if c == "<":
        return text.find(">", i) + 1 or len(text)
    i += 1
    while i < len(text) and not text[i].isspace() and text[i] not in _DELIMITERS:
        i += 1
    return i


def _indirect(doc: pymupdf.Document, item: str) -> str:
    if not item.startswith("<<"):
        return item
    xref = doc.get_new_xref()
    doc.update_object(xref, item)
    return f"{xref} 0 R"


def _set(doc: pymupdf.Document, holder: int, key: str, value: str) -> None:
    kind, old = doc.xref_get_key(holder, key)
    if kind == "xref":
        doc.update_object(int(old.split()[0]), value)
    else:
        doc.xref_set_key(holder, key, value)


def _pdf_name(text: str) -> str:
    return "/" + "".join(
        c if (c.isascii() and c.isalnum()) or c in "-._" else f"#{ord(c):02X}" for c in text
    )


def _flat(doc: pymupdf.Document, xref: int) -> bool:
    """Annotations without area need no appearance."""
    rect = doc.xref_get_key(xref, "Rect")[1].strip("[] ").split()
    try:
        x0, y0, x1, y1 = (float(v) for v in rect)
    except ValueError:
        return True
    return x0 == x1 or y0 == y1


def _is_content(doc: pymupdf.Document, xref: int) -> bool:
    """Form XObjects (appearances included) and tiling patterns hold drawing operators."""
    return (_name(doc, xref, "Subtype") == "Form") or (
        doc.xref_get_key(xref, "PatternType") == ("int", "1")
    )


def _drop(doc: pymupdf.Document, xref: int, key: str) -> None:
    """Take ``key`` (a path like ``AcroForm/XFA``) out of the object, not just set it to null."""
    m = pymupdf.mupdf
    pdf = m.pdf_document_from_fz_document(doc.this)
    obj = m.pdf_trailer(pdf) if xref == -1 else m.pdf_load_object(pdf, xref)
    *path, last = key.split("/")
    parent = m.pdf_dict_getp(obj, "/".join(path)) if path else obj
    if parent.m_internal and m.pdf_is_dict(parent):
        m.pdf_dict_dels(parent, last)


def _deref(doc: pymupdf.Document, value: str) -> str:
    """A colour space written in place, or the object it points to."""
    if m := re.fullmatch(r"\s*(\d+) 0 R\s*", value):
        try:
            return doc.xref_object(int(m.group(1)), compressed=True)
        except RuntimeError:
            return ""
    return value


def _drop_annot(doc: pymupdf.Document, page: int, annot: int) -> None:
    popup = _ref(doc.xref_get_key(annot, "Popup"))
    gone = {annot, popup}
    kind, value = doc.xref_get_key(page, "Annots")
    target = int(value.split()[0]) if kind == "xref" else None
    if target:
        value = doc.xref_object(target, compressed=True)
    kept = " ".join(f"{x} 0 R" for x in map(int, _REF.findall(value)) if x not in gone)
    if target:
        doc.update_object(target, f"[{kept}]")
    else:
        doc.xref_set_key(page, "Annots", f"[{kept}]")
