"""The native edit gate as regression tests, plus tests that the verifier really notices damage."""

import sys
from pathlib import Path

import pymupdf
import pypdfium2 as pdfium
import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "spikes"))
import edit_gate
from pdfunleashed.infrastructure.pdf import text_edit as te
from pdfunleashed.infrastructure.pdf.content_stream import operations

KNOWN_REFUSED = {"htmlbox"}  # text inside a form XObject


@pytest.fixture(autouse=True)
def _out(fixtures, monkeypatch):
    monkeypatch.setattr(edit_gate.build_fixtures, "OUT", fixtures)


@pytest.mark.parametrize("case", edit_gate.GATE, ids=lambda c: f"{c[0]}-{c[2]}")
def test_gate_case(case):
    status, reason, _, _ = edit_gate.run(te.replace_text, *case)
    assert status == ("BLOCKED" if case[0] in KNOWN_REFUSED else "SAFE"), reason


@pytest.mark.parametrize("case", edit_gate.MUST_BLOCK, ids=lambda c: c[4])
def test_must_block(case):
    status, reason, _, _ = edit_gate.run(te.replace_text, *case[:4])
    assert status == "BLOCKED"
    assert reason


def test_source_bytes_are_untouched_and_old_text_is_gone(fixtures):
    source = (fixtures / "base14_text.pdf").read_bytes()
    copy = bytes(source)
    result = te.replace_text(source, 0, "Zahlbar", "Bezahlt")
    assert source == copy
    doc = pymupdf.open("pdf", result.data)
    raw = b"".join(
        doc.xref_stream(x) or b"" for x in range(1, doc.xref_length()) if doc.xref_is_stream(x)
    )
    assert b"Zahlbar" not in raw and b"Zahlbar".hex().encode() not in raw
    assert "Zahlbar" not in pdfium.PdfDocument(result.data)[0].get_textpage().get_text_range()


def test_cmyk_colour_operator_survives(fixtures):
    """MuPDF reports CMYK text as RGB; re-inserting it would silently convert the colour space."""
    source = (fixtures / "cmyk_text.pdf").read_bytes()
    result = te.replace_text(source, 0, "CMYK", "Cyan")

    def colours(data):
        ops = operations(pymupdf.open("pdf", data)[0].read_contents())
        return [
            (o.operator, [t.value for t in o.operands]) for o in ops if o.operator in ("k", "rg")
        ]

    assert colours(source) == colours(result.data)
    assert any(op == "k" for op, _ in colours(result.data))


def test_encryption_is_kept(fixtures):
    doc = pymupdf.open(fixtures / "encrypted.pdf")
    doc.authenticate("geheim")
    with pytest.raises(te.EditRefused):  # bytes need the password again: refused, not decrypted
        te.replace_text((fixtures / "encrypted.pdf").read_bytes(), 0, "Total", "Summe")


# ---------------------------------------------------------------- the verifier itself
def damage(fixtures, name, needle, replacement, mutate):
    """Make a correct edit, then damage the result; verify() must refuse it."""
    source = (fixtures / f"{name}.pdf").read_bytes()
    before = pymupdf.open("pdf", source)
    target = te.locate(before[0], needle)
    after = pymupdf.open("pdf", te.replace_text(source, 0, needle, replacement).data)
    te.verify(before, after, target, replacement)  # sane without damage
    mutate(after)
    after = pymupdf.open("pdf", after.tobytes())
    with pytest.raises(te.EditRefused):
        te.verify(before, after, target, replacement)


def _swap_font(doc):
    page = doc[0]
    s = page.read_contents()
    fonts = {f[3].split("+")[-1]: f[4] for f in page.get_fonts()}
    bold, regular = (next(v for k, v in fonts.items() if ("Bold" in k) is b) for b in (True, False))
    x = page.get_contents()[0]
    doc.update_stream(x, s.replace(f"/{bold} ".encode(), f"/{regular} ".encode()))
    assert page.read_contents() != s


DAMAGE = {
    "extra_mark": lambda d: d[0].draw_line((300, 600), (320, 600)),
    "extra_text": lambda d: d[0].insert_text((300, 700), "x"),
    "white_box": lambda d: d[0].draw_rect(
        pymupdf.Rect(60, 125, 300, 145), fill=(1, 1, 1), color=None
    ),
    "rotated": lambda d: d[0].set_rotation(90),
    "page_added": lambda d: d.new_page(),
    "cropped": lambda d: d[0].set_cropbox(pymupdf.Rect(0, 0, 500, 800)),
}


@pytest.mark.parametrize("kind", DAMAGE)
def test_verifier_notices(fixtures, kind):
    damage(fixtures, "base14_text", "Zahlbar", "Bezahlt", DAMAGE[kind])


def test_verifier_notices_lost_bold(fixtures):
    """Regression: comparing only the *set* of styles let a flattened bold run through."""
    damage(fixtures, "styled_runs", "Frist", "First", _swap_font)


def test_verifier_notices_deleted_link(fixtures):
    damage(
        fixtures,
        "links_and_widgets",
        "Details",
        "Angaben",
        lambda d: d[0].delete_link(d[0].get_links()[0]),
    )


def test_verifier_notices_removed_attachment(fixtures):
    damage(
        fixtures, "links_and_widgets", "Details", "Angaben", lambda d: d.embfile_del("notiz.txt")
    )


def test_verifier_notices_change_on_another_page(fixtures):
    damage(
        fixtures,
        "links_and_widgets",
        "Details",
        "Angaben",
        lambda d: d[1].insert_text((90, 400), "x"),
    )
