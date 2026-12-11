"""A second start hands its files to the program that is running."""

import subprocess
import sys
import threading

import pytest

from pdfunleashed.infrastructure import single


@pytest.fixture
def where(tmp_path):
    return single.address(tmp_path)


def test_nobody_is_running(where, tmp_path):
    assert single.hand_over(where, [tmp_path / "a.pdf"]) is False


def test_files_arrive_from_another_process(where, tmp_path):
    got, done = [], threading.Event()

    def ring(files):
        got.append(files)
        done.set()

    bell = single.Doorbell(where, ring)
    with pytest.raises(OSError):
        single.Doorbell(where, ring)  # only one can have it
    code = (
        "import sys; from pathlib import Path; from pdfunleashed.infrastructure import single;"
        "sys.exit(not single.hand_over(sys.argv[1], [Path(a) for a in sys.argv[2:]]))"
    )
    name = tmp_path / "Übersicht mit Leerschlag.pdf"
    assert subprocess.run([sys.executable, "-c", code, where, str(name)]).returncode == 0
    assert done.wait(5) and got == [[name]]
    assert single.hand_over(where, []) and got[1] == []  # several in a row
    bell.close()


def test_nonsense_is_ignored(where):
    from multiprocessing.connection import Client

    got = []
    bell = single.Doorbell(where, got.append)
    for data in (b"\xff\xfe", b'{"a": 1}', b"[1, 2]"):
        with Client(where, "AF_PIPE") as pipe:
            pipe.recv_bytes()
            pipe.send_bytes(data)
            with pytest.raises((EOFError, OSError)):
                pipe.recv_bytes()
    assert not got
    bell.close()


def test_a_program_that_hangs_is_not_waited_for(where, monkeypatch):
    from multiprocessing.connection import Listener

    monkeypatch.setattr(single, "PATIENCE_S", 0.2)
    with Listener(where, "AF_PIPE"):
        assert single.hand_over(where, []) is False


def test_the_second_start_ends_at_once(tmp_path, fixtures):
    import os
    import time

    env = {**os.environ, "LOCALAPPDATA": str(tmp_path), "QT_QPA_PLATFORM": "offscreen"}
    start = [sys.executable, "-m", "pdfunleashed.app"]
    first = subprocess.Popen(start, env=env)
    try:
        where = single.address(tmp_path / "PDFUnleashed")
        until = time.monotonic() + 20
        while not single.hand_over(where, []) and time.monotonic() < until:
            time.sleep(0.2)
        again = subprocess.run([*start, str(fixtures / "base14_text.pdf")], env=env, timeout=15)
        assert again.returncode == 0 and first.poll() is None
        sessions = tmp_path / "PDFUnleashed" / "sessions"
        while not list(sessions.rglob("*.pdf")) and time.monotonic() < until:
            time.sleep(0.2)
        assert list(sessions.rglob("*.pdf"))  # the first one has opened it
    finally:
        first.terminate()
        first.wait(10)
