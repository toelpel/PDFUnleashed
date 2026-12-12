"""A document opens again where it was left: page, place and zoom."""

from pathlib import Path

import pytest
from test_editing import data, open_copy, settle, win  # noqa: F401

from pdfunleashed.infrastructure.storage.settings import Settings


def reopen(qtbot, win, view):  # noqa: F811
    path = view.path
    win.close_tab(win.views().index(view))
    qtbot.waitUntil(lambda: view not in win.views(), timeout=5000)
    win.open_path(path)
    qtbot.waitUntil(lambda: any(v.path == path for v in win.views()), timeout=15000)
    again = win.current_view()
    qtbot.waitUntil(lambda: again.canvas._rendered_once, timeout=15000)
    qtbot.waitUntil(lambda: again.canvas.current_page > 0, timeout=5000)
    return again


def test_page_and_zoom_come_back(qtbot, win, open_copy):  # noqa: F811
    view = open_copy("outline_50_pages", "Bericht")
    settle(qtbot, win)
    view.canvas.set_zoom(1.5)
    view.canvas.go_to_page(12)
    again = reopen(qtbot, win, view)
    assert again.canvas.current_page == 12
    assert again.canvas.zoom == pytest.approx(1.5) and again.canvas.fit is None
    # A fit to the whole page is kept as a fit, not as a number.
    again.canvas.set_fit("page")
    again.canvas.go_to_page(20)
    third = reopen(qtbot, win, again)
    assert third.canvas.current_page == 20 and third.canvas.fit == "page"


@pytest.mark.parametrize(("stored", "expected"), [
    ([3, 40], [3, 40, None]),
    ([3, 40, "page"], [3, 40, "page"]),
    ([3, 40, 1.25], [3, 40, 1.25]),
    ([3, 40, "huge"], [3, 40, None]),
    ([3, 40, 99.0], [3, 40, None]),
    ([3, 40, True], [3, 40, None]),
    ([-1, 40], None),
    ([True, 40], None),
    ("3", None),
    ([1, 2, 3, 4], None),
])  # fmt: skip
def test_stored_places_are_checked(tmp_path, stored, expected):
    s = Settings(tmp_path / "settings.json")
    s["places"] = {"C:\a.pdf": stored}
    assert s.place(Path("C:\a.pdf")) == expected


def test_the_usual_view_at_the_start_is_not_stored(tmp_path):
    s = Settings(tmp_path / "settings.json")
    s.set_place(Path("C:\a.pdf"), 0, 0, "width")
    assert s["places"] == {}
    s.set_place(Path("C:\a.pdf"), 0, 0, 2.0)
    assert s["places"] == {"C:\a.pdf": [0, 0, 2.0]}
