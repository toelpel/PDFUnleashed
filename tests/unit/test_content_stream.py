import pytest

from pdfunleashed.infrastructure.pdf.content_stream import ContentStreamError, operations, splice
from pdfunleashed.infrastructure.pdf.font_codec import parse_tounicode


def strings(data):
    return [t.value for op in operations(data) for t in op.operands if t.kind == "str"]


@pytest.mark.parametrize(
    ("src", "value"),
    [(rb"(a\(b\)c) Tj", b"a(b)c"), (rb"(a(b)c) Tj", b"a(b)c"), (rb"(\344\n) Tj", b"\xe4\n"),
     (b"<41 4> Tj", b"A@"), (b"(a\\\nb) Tj", b"ab"), (rb"(\53x) Tj", b"+x")],
)  # fmt: skip
def test_string_forms(src, value):
    assert strings(src) == [value]


def test_operators_and_offsets():
    data = b"q 1 0 0 1 5 5 cm /F1 12 Tf [(A)-20<42>] TJ Q % (kein) Tj"
    ops = list(operations(data))
    assert [o.operator for o in ops] == ["q", "cm", "Tf", "TJ", "Q"]
    assert data[ops[3].start : ops[3].end] == b"[(A)-20<42>] TJ"


def test_inline_image_data_is_opaque():
    assert strings(b"BI /W 1 /H 1 ID \x00(\xff) Tj EI (echt) Tj") == [b"echt"]


@pytest.mark.parametrize("bad", [b"(offen", b"<4", b"BI ID abc", b"<zz> Tj"])
def test_uncertain_streams_are_refused(bad):
    with pytest.raises(ContentStreamError):
        list(operations(bad))


def test_splice_only_touches_the_given_range():
    assert splice(b"0123456789", [(2, 4, b"XY"), (7, 8, b"")]) == b"01XY45689"
    with pytest.raises(ContentStreamError):
        splice(b"0123", [(0, 3, b""), (2, 4, b"")])


def test_tounicode_ranges_and_ligatures():
    cmap = b"""2 beginbfchar <0001> <0041> <0002> <00660069> endbfchar
    2 beginbfrange <0010> <0012> <0061> <0020> <0021> [<0058> <0059>] endbfrange"""
    table, width = parse_tounicode(cmap)
    assert width == 2
    assert table == {1: "A", 2: "fi", 16: "a", 17: "b", 18: "c", 32: "X", 33: "Y"}
