"""Per-user setup, in a temporary profile and registry key."""

import contextlib
import os
import shutil
import subprocess
import uuid
import winreg
from pathlib import Path

import pytest

from pdfunleashed.infrastructure import processes, setup
from pdfunleashed.infrastructure.storage.sessions import SessionStore


@pytest.fixture
def places(tmp_path):
    key = rf"Software\PDFUnleashedTest-{uuid.uuid4().hex[:8]}"
    yield setup.Places(
        tmp_path / "Programme ü" / "PDF Unleashed", tmp_path / "Menü", tmp_path / "Desktop", key
    )
    setup._delete_tree(key)


@pytest.fixture
def portable(tmp_path):
    root = tmp_path / "Download" / "PDFUnleashed"
    for name in ("runtime/pythonw.exe", "app/pdfunleashed/app.py", "PDF Unleashed.ico"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"neu")
    return root


def read(key, name=""):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
        return winreg.QueryValueEx(handle, name)[0]


def test_install_and_uninstall(places, portable):
    setup.install(portable, places)
    assert setup.is_installed(places)
    assert portable.exists()  # the download stays
    starter = places.target / "runtime" / "pythonw.exe"
    command = read(rf"{places.classes}\{setup.PROG_ID}\shell\open\command")
    assert command == f'"{starter}" -m pdfunleashed.app "%1"'
    assert read(rf"{places.classes}\.pdf\OpenWithProgids", setup.PROG_ID) == ""
    with pytest.raises(OSError):
        read(rf"{places.classes}\.pdf")  # the default program is not touched
    assert read(rf"{places.registry}\RegisteredApplications", setup.NAME) == places.capabilities
    assert read(rf"{places.capabilities}\FileAssociations", ".pdf") == setup.PROG_ID
    assert not places.desktop_shortcut.exists()  # only when wanted
    setup.install(portable, places, desktop=True)
    assert places.desktop_shortcut.exists()
    assert "--uninstall" in read(places.uninstall, "UninstallString")
    setup.unregister(places)
    assert not places.shortcut.exists() and not places.desktop_shortcut.exists()
    with pytest.raises(OSError):
        read(rf"{places.registry}\RegisteredApplications", setup.NAME)
    for key in (rf"{places.classes}\{setup.PROG_ID}", places.uninstall, places.capabilities):
        with pytest.raises(OSError):
            read(key)
    with pytest.raises(OSError):
        read(rf"{places.classes}\.pdf\OpenWithProgids", setup.PROG_ID)


def test_the_shortcut_works(places, portable):
    setup.install(portable, places)
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($args[0]);"
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$s.TargetPath;$s.Arguments;$s.IconLocation;$s.WorkingDirectory"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"& {{{script}}} '{places.shortcut}'"],
        capture_output=True, encoding="utf-8", check=True,
    ).stdout.split("\n")  # fmt: skip
    assert out[0].strip() == str(places.target / "runtime" / "pythonw.exe")
    assert out[1].strip() == "-m pdfunleashed.app"
    assert out[2].strip() == f"{places.target / 'PDF Unleashed.ico'},0"
    assert out[3].strip() == str(places.target)
    assert setup.APP_ID.encode("utf-16-le") in places.shortcut.read_bytes()


def test_update_replaces_everything(places, portable):
    setup.install(portable, places)
    (places.target / "app" / "alt.py").write_text("alt")
    setup.install(portable, places)
    assert not (places.target / "app" / "alt.py").exists()
    assert [p.name for p in places.target.parent.iterdir()] == ["PDF Unleashed"]


def test_a_running_installation_is_left_alone(places, portable):
    setup.install(portable, places)
    busy = places.target / "runtime" / "pythonw.exe"
    busy.write_bytes(b"laeuft")
    with busy.open("rb"), pytest.raises(OSError):
        setup.install(portable, places)
    assert busy.read_bytes() == b"laeuft"
    assert [p.name for p in places.target.parent.iterdir()] == ["PDF Unleashed"]


def _start_copy(folder):
    """A harmless program running from ``folder``; not from its working directory."""
    exe = folder / "runtime" / "pythonw.exe"
    shutil.copy(Path(os.environ["SYSTEMROOT"]) / "System32" / "PING.EXE", exe)
    return subprocess.Popen(
        [exe, "-n", "60", "127.0.0.1"], cwd="C:/", stdout=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )  # fmt: skip


def test_a_running_copy_is_not_renamed_away(places, portable):
    """Windows would allow it, and the old program would go on answering for the new one."""
    setup.install(portable, places)
    running = _start_copy(places.target)
    try:
        assert running.pid in setup.others(places)
        with pytest.raises(PermissionError):
            setup.install(portable, places)
        moved = places.target.with_name("PDF Unleashed.old-abc123")  # as earlier setups did
        places.target.rename(moved)
        assert running.pid in setup.others(places)
        with pytest.raises(PermissionError):
            setup.install(portable, places)
        assert processes.close(setup.others(places))  # it has no window to ask
        assert running.wait(5) is not None
        setup.install(portable, places)
        assert [p.name for p in places.target.parent.iterdir()] == ["PDF Unleashed"]
    finally:
        running.kill()


def test_running_from_source_is_not_portable():
    assert setup.portable_root() is None


def test_only_the_own_folder_is_ever_removed(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **_k: started.append(a))
    for name in ("Anderes", "PDF Unleashed"):
        with contextlib.suppress(FileExistsError):
            (tmp_path / name).mkdir()
        setup.remove_folder_later(setup.Places(tmp_path / name, tmp_path, "Software\\X"))
    assert not started


def test_a_running_program_is_noticed(tmp_path):
    first, second = SessionStore(tmp_path), SessionStore(tmp_path)
    assert second.others_running()
    first.close()
    assert not second.others_running()
    second.close()


def test_the_default_program_is_asked_of_windows(monkeypatch):
    assert setup.Places().desktop.is_dir()
    monkeypatch.setattr(setup, "PROG_ID", "Nobody.Has.This")
    assert setup.is_default() is False
    choice = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice"
    try:
        chosen = read(choice, "ProgId")
    except OSError:
        pytest.skip("nobody has chosen a program for PDFs on this computer")
    monkeypatch.setattr(setup, "PROG_ID", chosen)
    assert setup.is_default() is True


def test_install_from_the_command_line(tmp_path, portable, monkeypatch):
    from pdfunleashed import app

    monkeypatch.setattr(setup, "portable_root", lambda: None)
    assert app.install(["app", "--install"]) == 2
    monkeypatch.setattr(setup, "portable_root", lambda: portable)
    seen = []
    monkeypatch.setattr(setup, "_register", lambda places, **how: seen.append((places, how)))
    box = tmp_path / "Kiste"
    assert app.install(["app", "--install", "--desktop", "--sandbox", str(box)]) == 0
    assert (box / "PDF Unleashed" / "runtime" / "pythonw.exe").is_file()
    assert seen[0][1] == {"desktop": True, "menu": True, "assoc": True}
    assert "Sandbox" in seen[0][0].registry
    assert app.install(["app", "--install", "--unknown"]) == app.BAD_OPTION

    def busy(*_args, **_how):
        raise PermissionError

    monkeypatch.setattr(setup, "install", busy)
    assert app.install(["app", "--install", "--sandbox", str(box)]) == app.RUNNING


def test_options_of_the_setup_program(places, portable, monkeypatch, tmp_path):
    """A folder of one's own, without menu entry and «Öffnen mit», with rules for everybody;
    an update keeps all of it, and the models put there."""
    from pdfunleashed import app

    monkeypatch.setattr(setup, "portable_root", lambda: portable)
    own = tmp_path / "Werkzeuge" / "PDF"
    log = tmp_path / "setup.log"
    sandbox = ["--sandbox", str(tmp_path / "box"), "--target", str(own), "--log", str(log)]
    code = app.install(["app", "--install", *sandbox, "--no-menu", "--no-assoc", "--no-updates",
                        "--no-ai", "--language", "fr"])  # fmt: skip
    assert code == 0, log.read_text("utf-8")
    assert (own / setup.STARTER).is_file()
    assert setup.record(own) == {"scope": "user", "desktop": False, "menu": False, "assoc": False}
    assert setup.policy(own) == {"updates": False, "ai": False, "language": "fr"}
    assert "Installiert in" in log.read_text("utf-8")
    sandbox_places = setup.Places(own, tmp_path / "box" / "Menu", tmp_path / "box" / "Desktop",
                                  r"Software\PDFUnleashedSandbox")  # fmt: skip
    try:
        assert not sandbox_places.shortcut.exists()
        with pytest.raises(OSError):
            read(rf"{sandbox_places.classes}\{setup.PROG_ID}")
        assert "--quiet" in read(sandbox_places.uninstall, "QuietUninstallString")
        # models and rules go along when a new version replaces the folder
        (own / "models" / "meaning").mkdir(parents=True)
        (own / "models" / "meaning" / "model.onnx").write_bytes(b"gewichte")
        (own / "app" / "alt.py").write_text("alt")
        setup.install(portable, sandbox_places, menu=False, assoc=False)
        assert not (own / "app" / "alt.py").exists()
        assert (own / "models" / "meaning" / "model.onnx").read_bytes() == b"gewichte"
        assert setup.policy(own)["ai"] is False
        assert setup.places_of(own).target == own
    finally:
        setup._delete_tree(r"Software\PDFUnleashedSandbox")


def test_a_folder_with_other_files_is_never_replaced(places, portable):
    places.target.mkdir(parents=True)
    (places.target / "Brief.docx").write_text("wichtig")
    with pytest.raises(setup.NotOurs):
        setup.install(portable, places)
    assert (places.target / "Brief.docx").read_text() == "wichtig"


def test_updates_take_over_the_folder_and_choices(places, portable, monkeypatch):
    from pdfunleashed.infrastructure import update

    setup.install(portable, places, desktop=True, menu=False)
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_k: started.append(command))
    monkeypatch.setattr(setup, "portable_root", lambda: places.target)
    update.install_when_closed(portable)
    command = [str(c) for c in started[0]]
    assert command[command.index("--same-as") + 1] == str(places.target)
    assert setup.record(places.target)["desktop"] is True


def test_runs_installed_follows_the_record(tmp_path, monkeypatch):
    root = tmp_path / "Irgendwo"
    (root / "runtime").mkdir(parents=True)
    monkeypatch.setattr(setup, "portable_root", lambda: root)
    assert not setup.runs_installed()  # a portable copy
    (root / setup.RECORD).write_text('{"scope": "user"}')
    assert setup.runs_installed()
    (root / setup.RECORD).write_text('{"scope": "machine"}')
    assert not setup.runs_installed()  # the administrator updates it
    assert setup.places_of(root).hive == winreg.HKEY_LOCAL_MACHINE


def test_models_from_a_folder_instead_of_the_internet(tmp_path, monkeypatch, portable):
    import hashlib

    from pdfunleashed import app
    from pdfunleashed.infrastructure.ai import models

    weights = b"kleines modell"
    fake = {"meaning": {"model": "x", "license": "MIT", "repo": "a/b", "revision": "0" * 40,
                        "files": {"model.onnx": {"path": "onnx/m.onnx", "size": len(weights),
                                                 "sha256": hashlib.sha256(weights).hexdigest()}}}}  # fmt: skip
    monkeypatch.setattr(models, "MANIFEST", fake)
    monkeypatch.setattr(app, "MODEL_NAMES", ("meaning",))
    monkeypatch.setattr(setup, "portable_root", lambda: portable)
    source = tmp_path / "Freigabe"
    (source / "meaning").mkdir(parents=True)
    (source / "meaning" / "model.onnx").write_bytes(weights)
    own, log = tmp_path / "Ziel", tmp_path / "log.txt"
    base = ["app", "--install", "--sandbox", str(tmp_path / "box"), "--target", str(own),
            "--log", str(log)]  # fmt: skip
    try:
        assert app.install([*base, "--models", "all", "--model-source", str(source)]) == 0
        assert models.Model("meaning", own / "models" / "meaning").installed
        (source / "meaning" / "model.onnx").write_bytes(b"anderes modell")
        import shutil

        shutil.rmtree(own / "models")
        assert (
            app.install([*base, "--models", "meaning", "--model-source", str(source)]) == app.FAILED
        )
        assert "nicht geladen" in log.read_text("utf-8")
        assert app.install([*base, "--models", "gibtsnicht"]) == app.BAD_OPTION
    finally:
        setup._delete_tree(r"Software\PDFUnleashedSandbox")


def test_quiet_uninstall_asks_nothing(places, portable, monkeypatch, tmp_path, qapp):
    from pdfunleashed import app
    from pdfunleashed.ui import setup_dialogs

    setup.install(portable, places, desktop=True)
    data = tmp_path / "Daten"
    (data / "sessions").mkdir(parents=True)
    monkeypatch.setattr(app, "data_folder", lambda: data)  # never the real one
    monkeypatch.setattr(setup, "portable_root", lambda: places.target)
    monkeypatch.setattr(setup, "places_of", lambda _root: places)
    removed = []
    monkeypatch.setattr(setup, "remove_folder_later", lambda p: removed.append(p.target))
    asked = []
    monkeypatch.setattr(setup_dialogs, "_choose", lambda *a: asked.append(a) or 0)
    monkeypatch.setattr(setup_dialogs.QMessageBox, "information", lambda *a: asked.append(a))
    assert setup_dialogs.uninstall(quiet=True) == 0
    assert not asked and removed == [places.target]
    assert not places.shortcut.exists() and not places.desktop_shortcut.exists()
    with pytest.raises(OSError):
        read(places.uninstall)
    assert not data.exists()
