"""Generate every PDF fixture. Nothing here is copied from a private document.

Fonts: Base-14 names and the OFL "FiraGO" family from ``pymupdf-fonts``.
Run: ``uv run python tests/fixtures/build_fixtures.py [outdir]``
"""

from __future__ import annotations

import io
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pymupdf
import signed_pdfs
from PIL import Image, ImageDraw

OUT = Path(__file__).parent / "generated"
BUILDERS: dict[str, Callable[[], pymupdf.Document]] = {}

LOREM = (
    "Der Ausbau erneuerbarer Energien ist ein zentraler Baustein für den Klimaschutz "
    "und eine unabhängige, sichere Energieversorgung. In diesem Bericht zeigen wir die "
    "wichtigsten Entwicklungen, Ergebnisse und Ziele für die nächsten Jahre."
)


def fixture(fn: Callable[[], pymupdf.Document]):
    BUILDERS[fn.__name__] = fn
    return fn


def _a4(doc: pymupdf.Document | None = None) -> tuple[pymupdf.Document, pymupdf.Page]:
    doc = pymupdf.open() if doc is None else doc  # an empty Document is falsy
    return doc, doc.new_page(width=595, height=842)


def _image(w=200, h=120, color=(200, 220, 245), mode="RGB") -> bytes:
    im = Image.new(mode, (w, h), color)
    d = ImageDraw.Draw(im)
    for i in range(0, w, 20):
        d.line((i, 0, w - i, h), fill=(90, 140, 200) if mode == "RGB" else (90, 140, 200, 120))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _write(page, pos, text, font="figo", size=12, **kw):
    tw = pymupdf.TextWriter(page.rect)
    tw.append(pos, text, font=pymupdf.Font(font), fontsize=size)
    tw.write_text(page, **kw)


def _raw(doc, page, stream: bytes, fonts: dict[str, str] | None = None):
    """Append a hand-written content stream with the given font dictionaries."""
    for name, obj in (fonts or {}).items():
        x = doc.get_new_xref()
        doc.update_object(x, obj)
        owner, path = page.xref, "Resources"
        kind, ref = doc.xref_get_key(owner, path)
        if kind == "xref":
            owner, path = int(ref.split()[0]), ""
        doc.xref_set_key(owner, f"{path}/Font/{name}".lstrip("/"), f"{x} 0 R")
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")
    doc.update_stream(x, stream)
    refs = " ".join(f"{c} 0 R" for c in [*page.get_contents(), x])
    doc.xref_set_key(page.xref, "Contents", f"[{refs}]")


HELV = "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"


# --------------------------------------------------------------- plain text
@fixture
def base14_text():
    doc, page = _a4()
    page.insert_text((72, 100), "Rechnung Nr. 2025-001", fontname="hebo", fontsize=20)
    page.insert_text((72, 140), "Total CHF 1'250.00 inkl. MwSt.", fontname="helv", fontsize=12)
    page.insert_text((72, 160), "Zahlbar innert 30 Tagen.", fontname="helv", fontsize=12)
    return doc


@fixture
def unicode_text():
    doc, page = _a4()
    _write(page, (72, 100), "Zürich – Genève – Łódź – Čeština – Ελλάδα", size=14)
    _write(page, (72, 130), "Grösse: 12 µm, Preis: 99 €, Señor Ångström", size=12)
    return doc


@fixture
def embedded_full():
    doc, page = _a4()
    _write(page, (72, 100), "Vertrag zwischen Muster AG und Beispiel GmbH", size=13)
    _write(page, (72, 122), "Laufzeit: 24 Monate ab 1. März", size=13)
    return doc


@fixture
def subset_font():
    doc, page = _a4()
    _write(page, (72, 100), "Angebot vom 15. Mai, gültig bis 30. Juni", size=13)
    _write(page, (72, 122), "Menge 12 Stück zu 48.50", size=13)
    doc.subset_fonts()
    return doc


@fixture
def multiline_tight():
    doc, page = _a4()
    words, y, line = LOREM.split(), 100, ""
    for w in [*words, None]:
        if w is None or len(line) + len(w) > 52:
            _write(page, (72, y), line.strip(), size=14)
            y, line = y + 13.0, ""  # leading below the font size: glyph boxes overlap
        line += (w or "") + " "
    return doc


@fixture
def two_columns():
    doc, page = _a4()
    for x, tag in ((60, "Links"), (310, "Rechts")):
        for i in range(20):
            page.insert_text(
                (x, 100 + i * 15), f"{tag} Zeile {i + 1:02d} mit etwas Fülltext hier", fontsize=10
            )
    return doc


@fixture
def styled_runs():
    doc, page = _a4()
    tw = pymupdf.TextWriter(page.rect)
    _, p = tw.append((72, 100), "Die Frist beträgt ", font=pymupdf.Font("figo"), fontsize=12)
    _, p = tw.append(p, "zehn Tage", font=pymupdf.Font("figbo"), fontsize=12)
    tw.append(p, " ab Erhalt.", font=pymupdf.Font("figo"), fontsize=12)
    tw.write_text(page)
    return doc


@fixture
def duplicate_string():
    doc, page = _a4()
    for i in range(3):
        page.insert_text((72, 100 + i * 20), "Position 4711 Betrag 80.00", fontsize=12)
    return doc


# --------------------------------------------------------------- background
@fixture
def table_cells():
    doc, page = _a4()
    for r in range(4):
        for c, head in enumerate(("Artikel", "Menge", "Preis")):
            rect = pymupdf.Rect(72 + c * 120, 100 + r * 24, 192 + c * 120, 124 + r * 24)
            page.draw_rect(
                rect, color=(0.4, 0.5, 0.6), fill=(0.86, 0.92, 1) if r == 0 else (1, 1, 1)
            )
            text = head if r == 0 else (f"Teil {r}", str(r * 3), f"{r * 12}.50")[c]
            page.insert_text((rect.x0 + 6, rect.y1 - 8), text, fontsize=11)
    return doc


@fixture
def text_over_image():
    doc, page = _a4()
    page.insert_image(pymupdf.Rect(60, 60, 400, 260), stream=_image(340, 200))
    page.insert_text(
        (90, 150), "Titel auf Bild", fontsize=26, fontname="hebo", color=(0.1, 0.1, 0.4)
    )
    return doc


@fixture
def covered_text():
    doc, page = _a4()
    page.insert_text((90, 150), "Teilweise verdeckt", fontsize=22)
    page.insert_image(pymupdf.Rect(150, 120, 240, 170), stream=_image(90, 50))
    return doc


@fixture
def overlapping_images():
    doc, page = _a4()
    page.insert_image(pymupdf.Rect(72, 72, 300, 220), stream=_image())
    page.insert_image(
        pymupdf.Rect(180, 150, 420, 320), stream=_image(color=(240, 210, 180, 160), mode="RGBA")
    )
    page.insert_text((72, 400), "Zwei überlappende Bilder", fontsize=12)
    return doc


@fixture
def reused_image():
    doc = pymupdf.open()
    for p in range(2):
        _, page = _a4(doc)
        for i in range(2):
            rect = pymupdf.Rect(72, 72 + i * 160, 272, 192 + i * 160)
            page.insert_image(rect, stream=_image())  # identical bytes share one xref
        page.insert_text((72, 420), f"Seite {p + 1}: Bild mehrfach verwendet", fontsize=12)
    return doc


# --------------------------------------------------------------- geometry
def _rotated(deg):
    doc, page = _a4()
    page.insert_text((72, 100), f"Seite gedreht {deg} Grad", fontsize=14)
    page.insert_text((72, 130), "Kontrolltext bleibt gleich", fontsize=12)
    page.set_rotation(deg)
    return doc


@fixture
def rotated_page_90():
    return _rotated(90)


@fixture
def rotated_page_180():
    return _rotated(180)


@fixture
def rotated_page_270():
    return _rotated(270)


@fixture
def cropbox_offset():
    doc, page = _a4()
    page.insert_text((200, 300), "Text im CropBox-Versatz", fontsize=14)
    page.insert_text((200, 330), "Zweite Zeile bleibt", fontsize=12)
    page.set_cropbox(pymupdf.Rect(150, 200, 500, 700))
    return doc


@fixture
def cropbox_rotated():
    doc = cropbox_offset()
    doc[0].set_rotation(270)
    return doc


@fixture
def rotated_text():
    doc, page = _a4()
    page.insert_text((120, 400), "Vertikaler Randtext", fontsize=14, rotate=90)
    page.insert_text((200, 400), "Horizontaler Text daneben", fontsize=12)
    return doc


@fixture
def mixed_sizes():
    doc = pymupdf.open()
    for w, h in ((595, 842), (842, 595), (612, 792), (200, 900)):
        page = doc.new_page(width=w, height=h)
        page.insert_text((40, 60), f"{w} x {h} pt", fontsize=12)
    return doc


# --------------------------------------------------------------- producer quirks
@fixture
def spacing_tc_tj():
    doc, page = _a4()
    _raw(
        doc,
        page,
        b"BT /F1 12 Tf 0.6 Tc 72 740 Td (Gesperrter Text mit Tc) Tj ET\n"
        b"BT /F1 12 Tf 72 715 Td [(K)40(ern)-15(ing mit T)70(J Arr)10(ay)] TJ ET\n",
        {"F1": HELV},
    )
    return doc


@fixture
def horizontal_scale():
    doc, page = _a4()
    _raw(doc, page, b"BT /F1 12 Tf 80 Tz 72 740 Td (Schmal skalierter Text) Tj ET\n", {"F1": HELV})
    return doc


@fixture
def justified_tw():
    doc, page = _a4()
    _raw(
        doc,
        page,
        b"BT /F1 11 Tf 3.2 Tw 72 740 Td (Blocksatz mit Wortabstand in dieser Zeile) Tj "
        b"0 -14 Td 1.1 Tw (Die zweite Zeile hat anderen Abstand) Tj ET\n",
        {"F1": HELV},
    )
    return doc


@fixture
def cmyk_text():
    doc, page = _a4()
    page.insert_text((72, 100), "Farbe in CMYK", fontsize=18, color=(0.9, 0.6, 0, 0.1))
    return doc


@fixture
def transparent_text():
    doc, page = _a4()
    page.draw_rect(pymupdf.Rect(60, 80, 200, 110), fill=(1, 0.8, 0.2), color=None)
    page.insert_text((72, 100), "Halbtransparenter Text", fontsize=18, fill_opacity=0.4)
    return doc


@fixture
def outlined_text():
    doc, page = _a4()
    page.insert_text((72, 120), "Kontur Text", fontsize=36, render_mode=1)
    return doc


@fixture
def clipped_text():
    doc, page = _a4()
    _raw(
        doc,
        page,
        b"q 72 730 60 30 re W n BT /F1 14 Tf 72 740 Td (Abgeschnittener Text) Tj ET Q\n",
        {"F1": HELV},
    )
    return doc


@fixture
def form_xobject():
    src, sp = _a4()
    sp.insert_text((72, 60), "Kopfzeile Muster AG", fontsize=12)
    sp.set_cropbox(pymupdf.Rect(0, 0, 595, 90))
    doc = pymupdf.open()
    for i in range(2):
        _, page = _a4(doc)
        page.show_pdf_page(pymupdf.Rect(0, 0, 595, 90), src, 0)  # XObject is shared
        page.insert_text((72, 150), f"Inhalt der Seite {i + 1}", fontsize=12)
    return doc


@fixture
def type3_font():
    doc, page = _a4()
    g = doc.get_new_xref()
    doc.update_object(g, "<<>>")
    doc.update_stream(g, b"600 0 0 0 500 700 d1 0 0 500 700 re f")
    font = (
        f"<</Type/Font/Subtype/Type3/FontBBox[0 0 600 700]/FontMatrix[.001 0 0 .001 0 0]"
        f"/CharProcs<</A {g} 0 R/B {g} 0 R>>/Encoding<</Type/Encoding/Differences[65/A/B]>>"
        f"/FirstChar 65/LastChar 66/Widths[600 600]/Resources<<>>>>"
    )
    _raw(doc, page, b"BT /T3 24 Tf 72 740 Td (ABBA) Tj ET\n", {"T3": font})
    return doc


@fixture
def ligatures():
    doc, page = _a4()
    _write(page, (72, 100), "Die ﬁnale Auﬂage der Graﬁk", size=14)
    _write(page, (72, 125), "Normaler Text ohne Ligatur", size=14)
    return doc


@fixture
def overlapping_text():
    doc, page = _a4()
    page.insert_text((72, 100), "Unten liegender Text", fontsize=16)
    page.insert_text((75, 101), "Oben liegender Satz", fontsize=16, color=(0.8, 0, 0))
    return doc


@fixture
def htmlbox():
    doc, page = _a4()
    page.insert_htmlbox(
        pymupdf.Rect(72, 72, 500, 400),
        "<h2>Bericht</h2><p>Ein Absatz mit <b>fettem</b> und <i>kursivem</i> Text aus HTML.</p>",
    )
    return doc


@fixture
def rtl_text():
    doc, page = _a4()
    page.insert_htmlbox(
        pymupdf.Rect(72, 72, 500, 200), "<p>שלום עולם</p><p dir='rtl'>مرحبا بالعالم</p>"
    )
    return doc


@fixture
def qt_writer():
    """PDF from Qt's own PDF engine: CID TrueType subset plus ToUnicode."""
    from PySide6.QtCore import QBuffer, QIODevice, QMarginsF
    from PySide6.QtGui import QFont, QFontDatabase, QPageSize, QPainter, QPdfWriter
    from PySide6.QtWidgets import QApplication

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    fid = QFontDatabase.addApplicationFontFromData(pymupdf.Font("figo").buffer)
    family = QFontDatabase.applicationFontFamilies(fid)[0]
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    w = QPdfWriter(buf)
    w.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    w.setPageMargins(QMarginsF(20, 20, 20, 20))
    w.setResolution(300)
    p = QPainter(w)
    f = QFont(family)
    f.setPointSize(12)
    p.setFont(f)
    p.drawText(100, 200, "Quittung 4821 vom Dienstag")
    p.drawText(100, 290, "Betrag 1284 Franken dankend erhalten")
    p.end()
    del app
    return pymupdf.open("pdf", bytes(buf.data()))


# --------------------------------------------------------------- features to preserve
@fixture
def links_and_widgets():
    doc, page = _a4()
    page.insert_text((72, 100), "Siehe Webseite example.org fuer Details", fontsize=12)
    page.insert_link(
        {
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(150, 88, 240, 104),
            "uri": "https://example.org",
        }
    )
    page.add_highlight_annot(pymupdf.Rect(72, 88, 100, 104))
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.field_value = "kunde", pymupdf.PDF_WIDGET_TYPE_TEXT, "Muster"
    w.rect = pymupdf.Rect(72, 150, 200, 170)
    page.add_widget(w)
    _, p2 = _a4(doc)
    p2.insert_text((72, 100), "Zweite Seite", fontsize=12)
    doc.set_toc([[1, "Anfang", 1], [2, "Zweite", 2]])
    doc.embfile_add("notiz.txt", b"Anhang")
    doc.set_metadata({"title": "Testdokument", "author": "Fixture"})
    return doc


@fixture
def form():
    """Every kind of form field. Written by hand, as other programs lay them out."""
    doc, page = _a4()
    _a4(doc)
    page = doc[0]
    for y, text in (
        (114, "Name"), (164, "Bemerkung"), (244, "PLZ"), (274, "Land"), (324, "Farbe"),
        (374, "Anrede"), (404, "Newsletter"), (434, "Nummer"), (464, "Passwort"), (494, "Total"),
    ):  # fmt: skip
        page.insert_text((72, y), text, fontsize=11)
    doc[1].insert_text((72, 114), "Nochmals der Name", fontsize=11)

    def new(source: str, stream: bytes | None = None) -> int:
        x = doc.get_new_xref()
        doc.update_object(x, source)
        if stream is not None:
            doc.update_stream(x, stream)
        return x

    helv = new("<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>")
    zadb = new("<</Type/Font/Subtype/Type1/BaseFont/ZapfDingbats>>")
    look = "/Type/XObject/Subtype/Form/BBox[0 0 14 14]"
    box = b"0.5 w 0.5 0.5 13 13 re S "
    off = new(f"<<{look}>>", box)
    on = new(f"<<{look}>>", box + b"2 w 3 3 m 11 11 l 3 11 m 11 3 l S")
    states = f"/AP<</N<</Off {off} 0 R/%s {on} 0 R>>>>"
    fields, notes = [], {0: [], 1: []}

    def widget(rect, rest, n=0, top=True) -> int:
        x0, y0, x1, y1 = rect
        x = new(
            f"<</Type/Annot/Subtype/Widget/F 4/P {doc.page_xref(n)} 0 R"
            f"/Rect[{x0} {842 - y1} {x1} {842 - y0}]{rest}>>"
        )
        notes[n].append(x)
        if top:
            fields.append(x)
        return x

    def text(rect, name, rest="", n=0, top=True):
        edge = "/MK<</BC[0.6 0.6 0.6]>>/DA(/Helv 11 Tf 0 0 0.5 rg)"
        return widget(rect, f"{edge}/FT/Tx/T({name}){rest}", n, top)

    # One field shown on two pages
    shared = new("<</FT/Tx/T(name)/TU(Vorname und Name)/V()/DA(/Helv 0 Tf 0 g)>>")
    kids = [
        widget((170, 100, 400, 120), f"/Parent {shared} 0 R/MK<</BC[0.6 0.6 0.6]>>", 0, False),
        widget((200, 100, 400, 120), f"/Parent {shared} 0 R/MK<</BC[0.6 0.6 0.6]>>", 1, False),
    ]
    doc.xref_set_key(shared, "Kids", f"[{kids[0]} 0 R {kids[1]} 0 R]")
    fields.append(shared)
    text((170, 130, 400, 220), "bemerkung", f"/Ff {1 << 12}")
    text((170, 230, 250, 250), "plz", f"/Ff {1 << 24}/MaxLen 4")
    choice = "/FT/Ch/DA(/Helv 11 Tf 0 g)/MK<</BC[0.6 0.6 0.6]>>"
    widget((170, 260, 300, 280), f"{choice}/T(land)/Ff {1 << 17}"
           "/Opt[[(CH)(Schweiz)][(DE)(Deutschland)][(LI)(Liechtenstein)]]")  # fmt: skip
    widget((170, 290, 300, 350), f"{choice}/T(farbe)/Opt[(Rot)(Gelb)(Blau)]")
    radio = new(f"<</FT/Btn/T(anrede)/Ff {(1 << 15) | (1 << 14)}/V/Off>>")
    kids = [
        widget((x, 362, x + 14, 376), f"/Parent {radio} 0 R/AS/Off{states % name}", 0, False)
        for x, name in ((170, "Frau"), (200, "Herr"), (230, "Divers"))
    ]
    doc.xref_set_key(radio, "Kids", "[" + " ".join(f"{k} 0 R" for k in kids) + "]")
    fields.append(radio)
    widget((170, 392, 184, 406), f"/FT/Btn/T(news)/V/Off/AS/Off{states % 'Ja'}")
    text((170, 420, 300, 440), "nummer", "/Ff 1/V(A-4711)")
    text((170, 450, 300, 470), "geheim", f"/Ff {1 << 13}")
    total = new("<</S/JavaScript/JS(event.value = 42;)>>")
    text((170, 480, 300, 500), "total", f"/AA<</C {total} 0 R>>")
    for n, xrefs in notes.items():
        doc.xref_set_key(
            doc.page_xref(n), "Annots", "[" + " ".join(f"{x} 0 R" for x in xrefs) + "]"
        )
    every = " ".join(f"{x} 0 R" for x in fields)
    doc.xref_set_key(
        doc.pdf_catalog(), "AcroForm",
        f"<</Fields[{every}]/DR<</Font<</Helv {helv} 0 R/ZaDb {zadb} 0 R>>>>/DA(/Helv 0 Tf 0 g)"
        f"/CO[{fields[-1]} 0 R]>>",
    )  # fmt: skip
    return pymupdf.open("pdf", doc.tobytes())


@fixture
def existing_redaction():
    doc, page = _a4()
    page.insert_text((72, 100), "Dieser Satz ist zum Schwaerzen markiert", fontsize=12)
    page.insert_text((72, 140), "Harmloser Text", fontsize=12)
    page.add_redact_annot(pymupdf.Rect(72, 86, 300, 106))
    return doc


@fixture
def signed_flag():
    """Carries SigFlags and a signature field dictionary (not a valid signature)."""
    doc, page = _a4()
    page.insert_text((72, 100), "Signierter Vertrag", fontsize=12)
    x = doc.get_new_xref()
    doc.update_object(
        x,
        "<</FT/Sig/T(Sig1)/Type/Annot/Subtype/Widget/Rect[0 0 0 0]"
        "/V<</Type/Sig/Filter/Adobe.PPKLite/ByteRange[0 1 2 3]/Contents<00>>>>>",
    )
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"<</SigFlags 3/Fields[{x} 0 R]>>")
    return doc


@fixture
def optional_content():
    doc, page = _a4()
    oc = doc.add_ocg("Entwurf", on=True)
    page.insert_text((72, 100), "Text auf Ebene", fontsize=14, oc=oc)
    return doc


@fixture
def invisible_ocr():
    doc, page = _a4()
    page.insert_image(pymupdf.Rect(60, 60, 400, 260), stream=_image(340, 200))
    page.insert_text((90, 150), "Unsichtbare Textschicht", fontsize=16, render_mode=3)
    return doc


@fixture
def scan_page():
    _src, sp = _a4()
    sp.insert_htmlbox(
        pymupdf.Rect(60, 60, 535, 780), f"<h1>Gescannter Brief</h1><p>{LOREM}</p>" * 2
    )
    doc, page = _a4()
    pix = sp.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
    page.insert_image(page.rect, stream=pix.tobytes("jpeg", jpg_quality=70))
    return doc


@fixture
def outline_50_pages():
    doc = pymupdf.open()
    toc = []
    for i in range(50):
        _, page = _a4(doc)
        page.insert_htmlbox(
            pymupdf.Rect(60, 60, 535, 780), f"<h1>Kapitel {i + 1}</h1>" + f"<p>{LOREM}</p>" * 6
        )
        toc.append([1, f"Kapitel {i + 1}", i + 1])
    doc.set_toc(toc)
    return doc


@fixture
def flat_form():
    """A form as printed: blank lines, gaps of underscores, boxes, but no form fields.

    Places to fill in, top to bottom: name line, street gap, two check boxes, a box for a
    remark. Not places: the line under the heading, the filled-in town, the table grid, the
    ticked box.
    """
    doc, page = _a4()
    page.insert_text((60, 70), "Anmeldung Velotour", fontsize=20)
    page.draw_line((60, 76), (300, 76), width=1)  # underlines the heading: text right above
    page.insert_text((60, 140), "Name:", fontsize=11)
    page.draw_line((100, 142), (400, 142), width=0.7)  # blank
    page.insert_text((60, 180), "Strasse: ______________________________", fontsize=11)
    page.insert_text((60, 220), "Ort:", fontsize=11)
    page.insert_text((104, 218), "Bern", fontsize=11)  # already filled in
    page.draw_line((100, 222), (400, 222), width=0.7)
    page.draw_rect((60, 250, 72, 262), width=0.8)  # check box
    page.insert_text((80, 260), "Ich fahre mit", fontsize=11)
    page.draw_rect((60, 275, 72, 287), width=0.8)  # check box
    page.insert_text((80, 285), "Ich brauche ein Velo", fontsize=11)
    page.draw_rect((60, 300, 72, 312), width=0.8)  # ticked
    page.draw_line((62, 306), (66, 310), width=1.2)
    page.draw_line((66, 310), (71, 301), width=1.2)
    page.insert_text((80, 310), "Newsletter", fontsize=11)
    page.insert_text((60, 345), "Bemerkungen:", fontsize=11)
    page.draw_rect((60, 352, 535, 382), width=0.8)  # box for text
    for i in range(4):  # a table grid with headings
        y = 420 + 20 * i
        page.draw_line((60, y), (535, y), width=0.5)
    for x in (60, 300, 535):
        page.draw_line((x, 420), (x, 480), width=0.5)
    page.insert_text((64, 435), "Etappe", fontsize=10)
    page.insert_text((304, 435), "Distanz", fontsize=10)
    return doc


@fixture
def scaled_plan():
    """A plan that states its own scales, as drawing programs write them.

    Most of the page is 1:50 (a wall from (60, 100) to (343.46, 100) is 5 m long); a detail
    at the bottom right is 1:10.
    """
    doc, page = _a4()
    page.insert_text((60, 70), "Grundriss 1:50, Detail 1:10", fontsize=12)
    page.draw_line((60, 100), (60 + 283.4646, 100), width=2)
    page.draw_rect((350, 600, 550, 800), width=1)
    h = page.rect.height  # viewports are in PDF coordinates: y counts from the bottom

    def port(box, ratio, metres_per_point):
        x0, y0, x1, y1 = box
        return (f"<</Type/Viewport/BBox[{x0} {h - y1} {x1} {h - y0}]/Measure<</Type/Measure"
                f"/Subtype/RL/R({ratio})/X[<</Type/NumberFormat/U(m)/C {metres_per_point}>>]"
                "/D[<</U(m)/C 1>>]/A[<</U(sq m)/C 1>>]>>>>")  # fmt: skip

    mm = 25.4 / 72
    doc.xref_set_key(page.xref, "VP", "[" + port((40, 40, 560, 590), "1 : 50", mm * 50 / 1000)
                     + port((340, 590, 560, 810), "1 : 10", mm * 10 / 1000) + "]")  # fmt: skip
    return doc


ENCRYPTED_PASSWORD = "geheim"


def build_all(out: Path = OUT) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in BUILDERS.items():
        doc = fn()
        doc.save(out / f"{name}.pdf", garbage=1, deflate=True)
        doc.close()
    doc = base14_text()
    doc.save(
        out / "encrypted.pdf",
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw=ENCRYPTED_PASSWORD,
        owner_pw="besitzer",
    )
    data = (out / "base14_text.pdf").read_bytes()
    (out / "damaged.pdf").write_bytes(data[: len(data) * 2 // 3])
    (out / "not_a_pdf.pdf").write_bytes(b"Das ist kein PDF.")
    signed_pdfs.build(out)
    return out


if __name__ == "__main__":
    target = build_all(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
    print(f"{len(list(target.glob('*.pdf')))} fixtures in {target}")
