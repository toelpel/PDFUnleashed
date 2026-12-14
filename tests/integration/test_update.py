"""Updates from the releases, without the internet: a web server on this computer stands in."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from pdfunleashed import app
from pdfunleashed.infrastructure import processes, setup, update, web


@pytest.fixture
def server():
    """Serves ``pages`` by path: bytes are sent, text is where to go instead."""
    pages, seen = {}, []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            page = pages.get(self.path)
            self.send_response(404 if page is None else 302 if isinstance(page, str) else 200)
            if isinstance(page, str):
                self.send_header("Location", page)
            body = page if isinstance(page, bytes) else b""
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Set-Cookie", "who=you")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    httpd.pages, httpd.seen = pages, seen
    httpd.url = f"http://127.0.0.1:{httpd.server_port}"
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def fetch(url, limit=10_000_000, allowed=lambda *_: True):
    data = bytearray()
    web.fetch(url, data.extend, limit=limit, allowed=allowed)
    return bytes(data)


# ------------------------------------------------------------------ web
def test_fetching_follows_redirects_and_tells_nothing(server):
    big = os.urandom(300_000)
    server.pages.update({"/a": "/b?x=1", "/b?x=1": server.url + "/c", "/c": big})
    assert fetch(server.url + "/a") == big
    assert [path for path, _ in server.seen] == ["/a", "/b?x=1", "/c"]
    for _, headers in server.seen:
        assert set(headers) <= {"Connection", "User-Agent", "Host"}
        assert headers["User-Agent"] == "PDFUnleashed"


@pytest.mark.parametrize("path", ["/nothing", "/round", "/long"])
def test_fetching_gives_up(server, path):
    server.pages.update({"/round": "/round", "/long": b"x" * 2000})
    with pytest.raises(OSError):
        fetch(server.url + path, limit=1000)


def test_every_hop_has_to_be_allowed(server):
    server.pages["/a"] = "http://localhost:1/elsewhere"
    with pytest.raises(PermissionError):
        fetch(server.url + "/a", allowed=lambda _scheme, host: host == "127.0.0.1")
    with pytest.raises(OSError):
        fetch("http://127.0.0.1:1/")


def test_only_github_is_allowed():
    for good in ("github.com", "release-assets.githubusercontent.com"):
        assert update.allowed("https", good)
        assert not update.allowed("http", good)
    for bad in ("evilgithub.com", "github.com.evil.ch", "githubusercontent.com.evil.ch", ""):
        assert not update.allowed("https", bad)


# ------------------------------------------------------------------ what is announced
@pytest.mark.parametrize(
    ("a", "b", "newer"),
    [
        ("1.0.0", "0.9.9", True), ("0.10.0", "0.9.0", True), ("0.9.0", "0.9.0", False),
        ("0.8.9", "0.9.0", False), ("1.0", "0.9.0", False), ("1.0.0-rc1", "0.9.0", False),
        ("../../x", "0.9.0", False), ("0.9.0", "11.12.2026, 16:30", True),
    ],
)  # fmt: skip
def test_versions(a, b, newer):
    assert update.is_newer(a, b) is newer


def test_the_announcement_is_checked():
    good = {"version": "1.2.3", "size": 5, "sha256": "AB" * 32}
    release = update.read_manifest(b"\xef\xbb\xbf" + json.dumps(good).encode())
    assert release == update.Release("1.2.3", 5, "ab" * 32)
    for bad in (
        {"version": "../1"}, {"version": 1}, {"size": -1}, {"size": "5"}, {"size": True},
        {"size": update.MAX_BYTES + 1}, {"sha256": "ab"}, {"sha256": None},
    ):  # fmt: skip
        with pytest.raises(OSError):
            update.read_manifest(json.dumps({**good, **bad}).encode())
    for junk in (b"", b"[]", b"{}", b"\xff", b"null"):
        with pytest.raises(OSError):
            update.read_manifest(junk)


# ------------------------------------------------------------------ loading
def make_zip(path, version="1.2.3", extra=None):
    with zipfile.ZipFile(path, "w") as file:
        for name, text in {
            "runtime/pythonw.exe": "x", "app/pdfunleashed/app.py": "x",
            "build.txt": f"{version}\r\n11.12.2026, 16:30\r\n",
        }.items():  # fmt: skip
            file.writestr(f"PDFUnleashed/{name}", text)
        for name in extra or ():
            file.writestr(name, "x")
    data = path.read_bytes()
    return data, update.Release("1.2.3", len(data), hashlib.sha256(data).hexdigest())


@pytest.fixture
def offer(server, monkeypatch, tmp_path):
    monkeypatch.setattr(update, "PAGE", server.url)
    monkeypatch.setattr(update, "allowed", lambda *_: True)

    def go(**how):
        data, release = make_zip(tmp_path / "x.zip", **how)
        server.pages[f"/download/v1.2.3/{update.ARCHIVE}"] = data
        server.pages[f"/latest/download/{update.MANIFEST}"] = json.dumps(vars(release)).encode()
        return release

    return go


def test_a_release_is_loaded_once(offer, server, tmp_path):
    release = offer()
    assert update.latest() == release
    root = update.stage(tmp_path / "data", release)
    assert (root / "runtime" / "pythonw.exe").is_file() and setup.version(root) == "1.2.3"
    assert [p.name for p in (tmp_path / "data" / "updates").iterdir()] == ["1.2.3"]
    assert not list((tmp_path / "data").rglob("*.zip"))
    server.pages.clear()
    assert update.stage(tmp_path / "data", release) == root  # not again


@pytest.mark.parametrize("what", ["damaged", "short", "wrong version", "outside", "stopped"])
def test_a_bad_download_leaves_nothing_behind(offer, server, tmp_path, what):
    release = offer(
        version="1.2.4" if what == "wrong version" else "1.2.3",
        extra=["../../../evil.txt"] if what == "outside" else [],
    )
    path = f"/download/v1.2.3/{update.ARCHIVE}"
    if what == "damaged":
        server.pages[path] = server.pages[path][:-1] + b"!"
    elif what == "short":
        server.pages[path] = server.pages[path][:-9]
    error = update.Stopped if what == "stopped" else OSError
    with pytest.raises(error):
        update.stage(tmp_path / "data", release, lambda: what == "stopped")
    assert list((tmp_path / "data" / "updates").iterdir()) == []
    assert not list(tmp_path.rglob("evil.txt"))


def test_only_the_newest_is_kept(offer, tmp_path):
    data = tmp_path / "data"
    assert update.waiting(data, "1.0.0") is None
    root = update.stage(data, offer())
    for name in ("1.1.0", "1.9.0", "1.9.9.part"):  # older, not complete, broken off
        (data / "updates" / name).mkdir()
    assert update.waiting(data, "1.0.0") == ("1.2.3", root)
    assert [p.name for p in (data / "updates").iterdir()] == ["1.2.3"]
    assert update.waiting(data, "1.2.3") is None  # it has been installed
    assert list((data / "updates").iterdir()) == []


# ------------------------------------------------------------------ installing
@pytest.fixture
def stage(tmp_path, monkeypatch):
    """A loaded release and a sandbox with an older version installed."""
    root = tmp_path / "stage" / "PDFUnleashed"
    ping = os.path.join(os.environ["SYSTEMROOT"], "System32", "PING.EXE")
    for name in ("runtime/pythonw.exe", "app/pdfunleashed/app.py"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"new")
    (root / "build.txt").write_text("1.2.3\nheute")
    box = tmp_path / "box"
    target = box / setup.NAME
    shutil.copytree(root, target)
    (target / "build.txt").write_text("1.0.0\ngestern")
    shutil.copy(ping, target / "runtime" / "pythonw.exe")
    key = rf"Software\PDFUnleashedTest-{uuid.uuid4().hex[:8]}"
    places = setup.Places
    monkeypatch.setattr(setup, "Places", lambda *a: places(*a[:3], key) if a else places())
    monkeypatch.setattr(setup, "portable_root", lambda: root)
    yield box, target
    setup._delete_tree(key)


def test_the_update_waits_for_the_old_program(stage):
    box, target = stage
    running = subprocess.Popen(
        [target / "runtime" / "pythonw.exe", "-n", "4", "127.0.0.1"], cwd="C:/",
        stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
    )  # fmt: skip
    assert processes.image(running.pid)
    assert app.install(["app", "--install", "--wait", str(running.pid), "--sandbox", str(box)]) == 0
    assert running.poll() is not None
    assert setup.version(target) == "1.2.3"


@pytest.mark.parametrize("works", [True, False])
def test_restart_afterwards_whatever_happened(stage, monkeypatch, works):
    box, target = stage
    started = []
    monkeypatch.setattr(app.subprocess, "Popen", lambda command, **_: started.append(command))
    if not works:
        monkeypatch.setattr(setup, "install", lambda *_a, **_k: (_ for _ in ()).throw(OSError()))
    code = app.install(["app", "--install", "--sandbox", str(box), "--restart", "C:/Ü b.pdf"])
    assert code == (app.DONE if works else app.FAILED)
    assert started == [[target / setup.STARTER, "-m", "pdfunleashed.app", "C:/Ü b.pdf"]]


def test_a_program_started_in_the_meantime_is_left_alone(stage, monkeypatch):
    box, target = stage
    answers = iter([[], [], [4711]])
    monkeypatch.setattr(setup, "others", lambda _places=None: next(answers))
    assert app.install(["app", "--install", "--wait", "0", "--sandbox", str(box)]) == app.RUNNING
    assert setup.version(target) == "1.0.0"
    assert [p.name for p in box.iterdir() if p.name.startswith(setup.NAME)] == [setup.NAME]


def test_the_installer_outlives_the_program(tmp_path):
    """What is started at the end really runs, on its own, once the program is gone."""
    proof = tmp_path / "proof.txt"
    code = (
        "import sys, pathlib; from pdfunleashed.infrastructure import setup, update;"
        "setup.MODULE = ('-c', 'import sys, time, pathlib; time.sleep(1);"
        f"pathlib.Path({str(proof.as_posix())!r}.strip()).write_text(repr(sys.argv[1:]))');"
        "setup.STARTER = pathlib.Path(sys.executable);"
        "update.install_when_closed(pathlib.Path('x'), restart=True, files=['a b.pdf'])"
    ).replace("'" + proof.as_posix() + "'", '"' + proof.as_posix() + '"')
    program = subprocess.Popen([sys.executable, "-c", code])
    assert program.wait(20) == 0
    for _ in range(100):
        if proof.exists() and proof.read_text():
            break
        threading.Event().wait(0.1)
    arguments = eval(proof.read_text())
    assert arguments[:2] == ["--install", "--wait"] and arguments[3:] == ["--restart", "a b.pdf"]
