"""Emoji, arrows and currency signs: recognised, kept, written."""

import pymupdf
import pytest

from pdfunleashed.infrastructure.pdf import symbols, text_flow, text_section
from pdfunleashed.infrastructure.pdf.objects import PageContent
from pdfunleashed.infrastructure.pdf.text_edit import EditRefused

pytestmark = pytest.mark.skipif(
    symbols._emoji_face() is None, reason="needs the emoji font of Windows"
)
THUMB, HEART, DARK_THUMB = "\U0001f44d", "❤️", "\U0001f44d\U0001f3fd"
PARTY, CODER = "\U0001f389", "\U0001f469\U0001f3fd‍\U0001f4bb"


def test_an_emoji_is_one_character():
    text = f"a{THUMB}b{HEART}{DARK_THUMB}{CODER} →€"
    assert symbols.split(text) == [
        "a", THUMB, "b", HEART, DARK_THUMB, CODER, " ", "→", "€",
    ]  # fmt: skip
    assert symbols.split("1️⃣2") == ["1️⃣", "2"]
    assert not symbols.is_emoji("→") and symbols.is_sign("→")
    assert not symbols.is_sign("$") and not symbols.is_sign("ä")


def like_word(*emoji: str, font_name: str = "SegoeUIEmoji") -> pymupdf.Document:
    """Every colour a glyph of its own, all of them called spaces."""
    face = symbols._emoji_face()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Danke an alle", fontname="helv", fontsize=14)
    page.insert_text((72, 120), "Die zweite Zeile", fontname="helv", fontsize=14)
    xref = page.insert_font(
        fontname="EM", fontfile=symbols._windows_font("seguiemj.ttf"), set_simple=False
    )
    doc.xref_set_key(xref, "BaseFont", f"/{font_name}")
    child = int(doc.xref_get_key(xref, "DescendantFonts")[1].strip("[").split()[0])
    doc.xref_set_key(child, "BaseFont", f"/{font_name}")
    cmap = doc.get_new_xref()
    doc.update_object(cmap, "<<>>")
    doc.update_stream(cmap, (
        b"begincmap 1 begincodespacerange <0000> <ffff> endcodespacerange "
        b"1 beginbfchar <ffff> <0020> endbfchar endcmap"
    ))  # fmt: skip
    table, out, x = [], [], 170
    for char in emoji:
        for gid, colour in face.layers[symbols._emoji_glyphs()[char.replace("️", "")]]:
            r, g, b, _ = face.colour(colour) or (0, 0, 0, 255)
            out.append(
                f"q BT /EM 14 Tf 1 0 0 1 {x} 742 Tm "
                f"{r / 255:.3f} {g / 255:.3f} {b / 255:.3f} rg [<{gid:04x}>] TJ ET Q"
            )
            table.append(f"<{gid:04x}> <0020>")
        x += 26
    doc.update_stream(cmap, (
        "begincmap 1 begincodespacerange <0000> <ffff> endcodespacerange "
        f"{len(table)} beginbfchar {' '.join(table)} endbfchar endcmap"
    ).encode())  # fmt: skip
    doc.xref_set_key(xref, "ToUnicode", f"{cmap} 0 R")
    old = page.read_contents()
    doc.update_stream(page.get_contents()[0], old + b"\n" + "\n".join(out).encode())
    doc.xref_set_key(page.xref, "Contents", f"{page.get_contents()[0]} 0 R")
    return doc


def yellow(doc, clip) -> int:
    pix = doc[0].get_pixmap(clip=clip, dpi=144)
    return sum(
        pix.pixel(x, y)[0] > 220 and 150 < pix.pixel(x, y)[1] < 230 and pix.pixel(x, y)[2] < 120
        for x in range(pix.width) for y in range(pix.height)
    )  # fmt: skip


@pytest.mark.parametrize("font_name", ["SegoeUIEmoji", "CIDFont+F1"])
def test_the_emoji_of_word_are_recognised(font_name):
    doc = like_word(THUMB, HEART, DARK_THUMB, font_name=font_name)
    assert list(symbols.on_page(doc[0]).values()) == [THUMB, HEART, DARK_THUMB]
    found = text_section.describe(doc, 0, [60, 80, 400, 105])
    assert found["text"] == f"Danke an alle {THUMB} {HEART} {DARK_THUMB}"
    block = text_flow.describe(doc, 0, 80, 98)
    assert block["text"].startswith(f"Danke an alle {THUMB} {HEART} {DARK_THUMB}")
    own = [s for s in block["styles"] if not s.get("page")]  # others of the page are offered too
    assert len(own) == 1  # what is typed next to one is ordinary text


def reopened(doc) -> pymupdf.Document:
    return pymupdf.open("pdf", doc.tobytes(garbage=3, deflate=True))


def edit(doc, old: str, new: str, y: float = 98) -> dict:
    block = text_flow.describe(doc, 0, 80, y)
    runs = [[n, t.replace(old, new)] for n, t in block["runs"]]
    return text_flow.edit_block(doc, 0, 80, y, block["text"], runs)


def test_an_edited_line_keeps_its_emoji():
    doc = like_word(THUMB)
    edit(doc, "Danke an alle", "Danke ihr alle")
    doc = reopened(doc)
    assert yellow(doc, (170, 80, 300, 106)) > 100
    again = text_flow.describe(doc, 0, 80, 98)
    assert again["text"].startswith(f"Danke ihr alle {THUMB}")


def test_an_emoji_can_be_removed():
    doc = like_word(THUMB)
    edit(doc, f" {THUMB}", "")
    doc = reopened(doc)
    assert not yellow(doc, doc[0].rect) and not symbols.on_page(doc[0])
    assert "Danke an alle" in doc[0].get_text()


def test_text_with_an_emoji_is_moved_whole():
    doc = like_word(THUMB)
    rect = text_section.paragraphs(doc, 0)[0]
    text_section.move(doc, 0, rect, 30, 200)
    doc = reopened(doc)
    assert not yellow(doc, (0, 0, 600, 200))
    assert yellow(doc, (0, 270, 600, 330)) > 100
    assert list(symbols.on_page(doc[0]).values()) == [THUMB]


def test_rewriting_takes_the_emoji_along():
    doc = like_word(THUMB)
    area = [60, 80, 400, 125]
    found = text_section.describe(doc, 0, area)
    text_section.rewrite(doc, 0, area, found["text"], f"{found['text']} {PARTY} →")
    doc = reopened(doc)
    assert not symbols.on_page(doc[0])  # the old one is gone, not covered
    text = doc[0].get_text()
    assert text.count(THUMB) == 1 and PARTY in text and "→" in text


def test_an_unknown_emoji_is_never_lost(monkeypatch):
    doc = like_word(THUMB)
    monkeypatch.setattr(symbols, "_by_outline", dict)
    with pytest.raises(EditRefused, match="Emoji"):
        text_section.describe(doc, 0, [60, 80, 400, 105])
    with pytest.raises(EditRefused, match="Emoji"):
        text_flow.describe(doc, 0, 80, 98)


def plain() -> pymupdf.Document:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Preis in Franken", fontname="helv", fontsize=14)
    return doc


def test_signs_the_font_lacks_are_written():
    """Without asking: an arrow belongs to no typeface."""
    doc = plain()
    edit(doc, "Preis", f"Preis → ₿ € ✔ {PARTY} {CODER} {THUMB}")
    doc = reopened(doc)
    text = doc[0].get_text()
    for char in ("→", "₿", "€", "✔", PARTY, CODER, THUMB):
        assert char in text
    assert yellow(doc, doc[0].rect) > 50
    # They are ordinary text from now on.
    block = text_flow.describe(doc, 0, 80, 98)
    assert f"✔ {PARTY} {CODER} {THUMB} in Franken" in block["text"]
    edit(doc, f" {PARTY} {CODER}", "")
    text = reopened(doc)[0].get_text()
    assert PARTY not in text and THUMB in text and "→" in text


def test_a_text_box_shows_emoji():
    doc = plain()
    content = PageContent.load(doc, 0)
    made = content.put({
        "type": "text", "box": [72, 200, 200, 220], "size": 14,
        "text": f"Bravo {THUMB} {HEART} € → {CODER} und noch etwas mehr",
    })  # fmt: skip
    content.store()
    doc = reopened(doc)
    text = doc[0].get_text()
    assert THUMB in text and CODER in text and "→" in text
    assert made["box"][3] - made["box"][1] > 30  # it broke the line
    assert yellow(doc, (72, 190, 300, 240)) > 100
    assert PageContent.load(doc, 0).objects[0]["text"].startswith(f"Bravo {THUMB}")


def test_one_font_holds_the_signs_of_a_document():
    doc = plain()
    names = {symbols.use(doc, doc[0], c) for c in (THUMB, "→", THUMB, CODER)}
    assert names == {("PSX1", 1), ("PSX1", 2), ("PSX1", 3)}


def test_copied_text_has_the_emoji(tmp_path):
    from pdfunleashed.infrastructure.pdf.engine import PdfEngine

    doc = like_word(THUMB)
    doc.save(tmp_path / "a.pdf", garbage=3, deflate=True)
    engine = PdfEngine()
    engine.open("s", str(tmp_path / "a.pdf"), str(tmp_path / "copy"))
    lines = engine.text("s", 0)
    assert any(THUMB in line["t"] for line in lines)
    assert all(len(line["t"]) == len(line["r"]) for line in lines)
    engine.close("s")
