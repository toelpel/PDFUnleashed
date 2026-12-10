import pytest

from pdfunleashed.ui.theme import DARK, LIGHT, contrast, stylesheet


@pytest.mark.parametrize("t", [LIGHT, DARK], ids=["light", "dark"])
def test_wcag_aa_contrast(t):
    text = [
        (t.text, t.app_bg), (t.text, t.panel), (t.text, t.hover), (t.text, t.selection),
        (t.text_secondary, t.app_bg), (t.text_secondary, t.panel), (t.accent, t.panel),
        (t.accent_hover, t.selection), (t.on_accent, t.accent), (t.on_accent, t.accent_hover),
        (t.on_accent, t.accent_pressed), (t.text, t.error_bg), (t.text, t.warning_bg),
    ]  # fmt: skip
    for fg, bg in text:
        assert contrast(fg, bg) >= 4.5, (fg, bg, contrast(fg, bg))
    for fg, bg in [
        (t.border_control, t.panel), (t.error, t.error_bg), (t.warning, t.warning_bg),
        (t.accent, t.app_bg),
    ]:  # fmt: skip
        assert contrast(fg, bg) >= 3, (fg, bg, contrast(fg, bg))


def test_stylesheet_has_no_unresolved_tokens():
    assert "$" not in stylesheet(LIGHT)
