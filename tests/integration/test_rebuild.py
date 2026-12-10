"""Document rebuild (O05)."""

import io

import pymupdf
import pytest
from PIL import Image

from pdfunleashed.domain import reflow
from pdfunleashed.domain.reflow import Line, Run
from pdfunleashed.infrastructure.pdf import rebuild
from pdfunleashed.infrastructure.pdf.errors import PdfError

SENTENCE = "Der Text auf dieser Seite fliesst neu und umbricht dabei an anderen Stellen. "


def made(doc, tmp_path, **options):
    out = tmp_path / "neu.pdf"
    report = rebuild.make(pymupdf.open(stream=doc.tobytes()), out, options)
    return pymupdf.open(out), report


def text(doc):
    found = " ".join(" ".join(p.get_text() for p in doc).split())
    return found.replace("ﬂ", "fl").replace("ﬁ", "fi")


def html(*pages):
    doc = pymupdf.open()
    for content in pages:
        doc.new_page().insert_htmlbox((60, 80, 535, 760), content)
    return doc


def test_paragraphs_lists_and_headings(tmp_path):
    body = f"<h1>Bericht</h1><p>{SENTENCE * 4}</p><ul><li>Eins</li><li>Zwei</li></ul><p>Ende.</p>"
    new, report = made(html(body), tmp_path)
    assert report["lost"] == 0 and new.page_count == 1
    assert new.get_toc() == [[1, "Bericht", 1]]
    assert "Bericht " + (SENTENCE * 4).strip() in text(new)
    assert "• Eins" in text(new) and "• Zwei Ende." in text(new)
    # Two paragraphs stay two.
    assert len({b[0] for b in new[0].get_text("blocks")}) >= 2


def test_larger_letters_take_more_room(tmp_path):
    doc = html(f"<p>{SENTENCE * 30}</p>")
    small, _ = made(doc, tmp_path)
    size = small[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["size"]
    small.close()
    large, report = made(doc, tmp_path, scale="large")
    assert large[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["size"] == pytest.approx(
        1.7 * size, abs=0.2
    )
    assert large.page_count > 1 and report["lost"] == 0


def columns():
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((60, 70), "Zwei Spalten auf einer Seite", fontsize=20)
    for x, word in ((60, "Links"), (310, "Rechts")):
        for i in range(12):
            p.insert_text(
                (x, 110 + 14 * i), f"{word} steht in der Zeile {i} noch mehr Text", fontsize=10
            )
    return doc


def test_columns_become_one(tmp_path):
    new, report = made(columns(), tmp_path)
    t = text(new)
    assert report["lost"] == 0
    assert t.rindex("Links") < t.index("Rechts")


def table(rows=3, pages=1):
    doc = pymupdf.open()
    for _ in range(pages):
        p = doc.new_page()
        for i in range(rows + 1):
            p.draw_line((60, 100 + 20 * i), (400, 100 + 20 * i))
            if i < rows:
                p.insert_text((64, 114 + 20 * i), f"Artikel {i}", fontsize=10)
                p.insert_text((304, 114 + 20 * i), f"{i}.50", fontsize=10)
        for x in (60, 300, 400):
            p.draw_line((x, 100), (x, 100 + 20 * rows))
    return doc


def test_ruled_table(tmp_path):
    new, report = made(table(), tmp_path)
    assert report["lost"] == 0
    found = new[0].find_tables().tables
    assert [t.extract() for t in found] == [[["Artikel 0", "0.50"], ["Artikel 1", "1.50"],
                                             ["Artikel 2", "2.50"]]]  # fmt: skip


def test_long_table_goes_over_pages(tmp_path):
    new, report = made(table(30, 3), tmp_path, scale="large")
    assert report["lost"] == 0 and new.page_count > 3


def test_table_without_lines(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    for i in range(4):
        p.insert_text((60, 100 + 16 * i), f"Posten {i}")
        p.insert_text((300, 100 + 16 * i), f"{i} Stück")
    new, report = made(doc, tmp_path)
    assert report["lost"] == 0
    words = new[0].get_text("words")
    posten = [w for w in words if w[4] == "Posten"]
    pieces = [w for w in words if w[4] == "Stück"]
    assert len(posten) == len(pieces) == 4
    for a, b in zip(posten, pieces, strict=True):
        assert abs(a[1] - b[1]) < 2 and b[0] > a[2] + 50


def numbered(n=4):
    doc = html(*(f"<h2>{i + 1}. Kapitel</h2><p>{SENTENCE * 3}</p>" for i in range(n)))
    for i, page in enumerate(doc):
        page.insert_text((60, 40), "Muster AG", fontsize=8)
        page.insert_text((280, 820), f"Seite {i + 1} von {n}", fontsize=8)
    return doc


def test_headers_and_footers(tmp_path):
    new, report = made(numbered(), tmp_path)
    assert report["repeated"] == 5 and report["lost"] == 0
    assert "Muster" not in text(new) and "Seite 1" not in text(new)
    assert [t[1] for t in new.get_toc()] == [f"{i}. Kapitel" for i in range(1, 5)]
    new.close()
    new, report = made(numbered(), tmp_path, furniture=True)
    assert report["repeated"] == 0 and text(new).count("Muster AG") == 4


def test_page_breaks_can_stay(tmp_path):
    new, _ = made(numbered(), tmp_path, pages=True)
    assert new.page_count == 4


def test_pictures_and_drawings(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (0, 160, 0)).save(buf, "PNG")
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((60, 60), "Über den Bildern")
    p.insert_image((60, 80, 210, 180), stream=buf.getvalue())
    p.draw_circle((150, 300), 40, fill=(1, 0, 0))
    p.draw_circle((190, 300), 40, fill=(0, 0, 1))
    p.draw_line((110, 340), (240, 260))
    p.insert_text((60, 420), "Unter den Bildern")
    new, report = made(doc, tmp_path)
    assert report["lost"] == 0
    sizes = [
        (round(pymupdf.Rect(i["bbox"]).width), round(pymupdf.Rect(i["bbox"]).height))
        for i in new[0].get_image_info()
    ]
    assert sizes[0] == (150, 100) and len(sizes) == 2
    blocks = [b[4].strip() for b in new[0].get_text("blocks", sort=True) if b[6] == 0]
    assert blocks == ["Über den Bildern", "Unter den Bildern"]


@pytest.mark.parametrize("turn", [90, 180, 270])
@pytest.mark.parametrize("lying", [False, True])
def test_turned_page(tmp_path, turn, lying):
    doc = pymupdf.open()
    box = (60, 80, 535, 760)
    doc.new_page().insert_htmlbox(box, f"<p>{SENTENCE * 3}</p>", rotate=turn if lying else 0)
    doc[0].set_rotation(turn)
    new, report = made(doc, tmp_path)
    assert (SENTENCE * 3).strip() in text(new) and report["lost"] == 0


def test_scan(tmp_path):
    buf = io.BytesIO()
    Image.new("L", (600, 800), 200).save(buf, "PNG")
    doc = pymupdf.open()
    doc.new_page().insert_image((0, 0, 595, 842), stream=buf.getvalue())
    with pytest.raises(PdfError) as e:
        made(doc, tmp_path)
    assert e.value.code == "no_text"
    doc[0].insert_text((60, 100), "Erkannter Text der Seite", render_mode=3)
    new, _ = made(doc, tmp_path)  # the text, now to be seen, without the picture
    assert "Erkannter Text der Seite" in text(new) and not new[0].get_images()
    ink = new[0].get_pixmap(colorspace="gray").samples
    assert min(ink) < 80


def test_marked_for_redaction(tmp_path):
    doc = html("<p>Geheim</p>")
    doc[0].add_redact_annot((60, 80, 200, 100))
    with pytest.raises(PdfError) as e:
        made(doc, tmp_path)
    assert e.value.code == "marks"


def test_markup_in_text_is_text(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_text((60, 100), "a < b && c > d <b>nicht fett</b> <img src='x'>")
    new, report = made(doc, tmp_path)
    assert report["lost"] == 0
    assert "<b>nicht fett</b> <img src='x'>" in text(new)


def test_white_text_can_be_read(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.draw_rect((50, 80, 400, 130), fill=(0, 0, 0.4))
    p.insert_text((60, 110), "Weiss auf Blau", color=(1, 1, 1))
    new, _ = made(doc, tmp_path)
    assert new[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["color"] == 0


def line(t, y, x0=60.0, x1=500.0, size=10.0):
    return Line((x0, y, x1, y + 12), [Run(t, size)])


@pytest.mark.parametrize(
    ("lines", "wanted"),
    [
        (["eine Zusam-", "menarbeit"], "eine Zusammenarbeit"),
        (["Ein- und", "Ausgang"], "Ein- und Ausgang"),
        (["der Vor-", "und Nachteil"], "der Vor- und Nachteil"),
        (["per E-", "Mail an"], "per E-Mail an"),
    ],
)
def test_hyphens(lines, wanted):
    parts = reflow.pieces([[line(t, 100 + 14 * i) for i, t in enumerate(lines)]])
    assert [p.text for p in parts] == [wanted]


def test_sentence_over_two_pages():
    long = "Ein Satz der so lang ist dass er auf der nächsten Seite weitergeht und erst"
    parts = reflow.pieces([[line(long, 700)], [line("dort aufhört.", 60, x1=150)]])
    assert [p.text for p in parts] == [long + " dort aufhört."]
