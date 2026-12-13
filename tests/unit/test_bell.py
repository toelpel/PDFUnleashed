"""Files another start hands over before the window exists are opened, not lost."""

import threading

from pdfunleashed.ui.boot import Bell


def _ring_from_another_thread(bell: Bell, files: list) -> None:
    t = threading.Thread(target=bell.ring, args=(files,))
    t.start()
    t.join()


def test_files_that_come_before_the_window_wait_for_it(qtbot):
    bell, got = Bell(), []
    _ring_from_another_thread(bell, ["a.pdf"])
    _ring_from_another_thread(bell, ["b.pdf", "c.pdf"])
    assert got == []
    bell.answer(got.append)
    assert got == [["a.pdf"], ["b.pdf", "c.pdf"]]
    _ring_from_another_thread(bell, ["d.pdf"])  # later ones go straight to the window
    qtbot.waitUntil(lambda: len(got) == 3, timeout=2000)
    assert got[2] == ["d.pdf"]
