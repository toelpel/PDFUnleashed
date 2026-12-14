import math

import pytest

from pdfunleashed.domain import measure
from pdfunleashed.domain.measure import Scale

A4_WIDTH = 595.2756  # points: 210 mm


@pytest.mark.parametrize("text, factor", [
    ("1:100", 100), (" 1 : 50 ", 50), ("2:1", 0.5), ("100", 100), ("1:2,5", 2.5),
])  # fmt: skip
def test_scales_as_people_write_them(text, factor):
    assert Scale.parse(text).factor == pytest.approx(factor)


@pytest.mark.parametrize("text", ["", "abc", "1:0", "0:5", "-1:100", "1:2:3"])
def test_bad_scales_are_explained(text):
    with pytest.raises(ValueError, match="Massstab"):
        Scale.parse(text)


def test_paper_width_at_full_size_and_on_a_plan():
    assert Scale().mm(A4_WIDTH) == pytest.approx(210)
    assert Scale.parse("1:100").mm(A4_WIDTH) == pytest.approx(21000)
    assert measure.format_length(Scale().mm(A4_WIDTH)) == "21 cm"
    assert measure.format_length(Scale.parse("1:100").mm(A4_WIDTH)) == "21 m"


def test_scale_from_a_known_length():
    s = Scale.from_known(A4_WIDTH / 2, 5000)  # half the page width is 5 m
    assert s.factor == pytest.approx(5000 / 105)
    assert Scale.from_known(72, 25.4).label() == "1:1"
    assert Scale(0.5).label() == "2:1"
    assert Scale(1234.5).label() == "1:1'230"
    assert Scale(49.95).label() == "1:50" and Scale(2.537).label() == "1:2.54"
    with pytest.raises(ValueError):
        Scale.from_known(0, 10)


def test_length_area_and_centre():
    square = [(0, 0), (72, 0), (72, 72), (0, 72)]
    assert measure.length(square) == 216
    assert measure.area(square) == 72 * 72
    assert measure.area(list(reversed(square))) == 72 * 72
    assert measure.centre(square) == (36, 36)
    one_inch = Scale().mm(72)
    assert measure.format_area(one_inch**2) == "645 mm²"
    assert measure.format_area(Scale.parse("1:100").mm(72) ** 2) == "6.45 m²"


def test_formats():
    assert measure.format_length(12.345) == "12.3 mm"
    assert measure.format_length(250) == "25 cm"
    assert measure.format_length(1_250_000) == "1'250 m"
    assert measure.format_area(50_000) == "500 cm²"


@pytest.mark.parametrize("end, expected", [
    ((100, 3), (100.045, 0)), ((3, 100), (0, 100.045)), ((70, 72), (100.42, 100.42)),
])  # fmt: skip
def test_shift_snaps_to_45_degrees(end, expected):
    x, y = measure.snapped((0, 0), end)
    assert math.hypot(x, y) == pytest.approx(math.hypot(*end))
    assert (x, y) == pytest.approx(
        tuple(v / math.hypot(*expected) * math.hypot(*end) for v in expected), abs=0.01
    )


@pytest.mark.parametrize(("conversion", "unit", "label"), [
    (25.4 / 72 * 50 / 1000, "m", "1:50"),
    (25.4 / 72 * 100, "mm", "1:100"),
    (1 / 72 * 96 / 12, "ft", "1:96"),  # 1/8 inch = 1 foot
    (1 / 72 * 96 / 12, " FT ", "1:96"),
])  # fmt: skip
def test_scale_from_a_plans_own_number_format(conversion, unit, label):
    assert Scale.from_pdf(conversion, unit).label() == label


@pytest.mark.parametrize(("conversion", "unit"), [(1, "furlong"), (0, "m"), (-1, "m"),
                                                  (float("nan"), "m"), (1, "sq m")])  # fmt: skip
def test_no_scale_from_what_is_not_one(conversion, unit):
    assert Scale.from_pdf(conversion, unit) is None


def test_angles():
    assert measure.angle((10, 0), (0, 0), (0, 10)) == pytest.approx(90)
    assert measure.angle((0, 10), (0, 0), (10, 0)) == pytest.approx(90)  # either way round
    assert measure.angle((-10, 0), (0, 0), (10, 0.001)) == pytest.approx(180, abs=0.01)
    assert measure.angle((10, 0), (0, 0), (10, 10)) == pytest.approx(45)
    assert measure.angle((10, 0), (0, 0), (10, -10)) == pytest.approx(45)
    assert measure.format_angle(47.26) == "47.3°" and measure.format_angle(90) == "90°"


def test_what_a_click_hits():
    assert measure.distance_to_line((5, 3), (0, 0), (10, 0)) == pytest.approx(3)
    assert measure.distance_to_line((14, 3), (0, 0), (10, 0)) == pytest.approx(5)
    assert measure.distance_to_line((1, 1), (0, 0), (0, 0)) == pytest.approx(2**0.5)
    square = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert measure.inside((5, 5), square) and not measure.inside((15, 5), square)
