"""Newer versions from the releases on GitHub (ADR-0009).

A small file next to each release says which version it is. The program itself is the ZIP of that
release; it is unpacked to the side, checked, and installed the same way the setup program does it
once nothing runs any more.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from . import setup, web

PAGE = "https://github.com/toelpel/PDFUnleashed/releases"
ARCHIVE = "PDFUnleashed-win-x64.zip"
MANIFEST = "update.json"
MAX_BYTES = 600_000_000  # of the download
MAX_UNPACKED = 2_000_000_000
_VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}", re.ASCII)


@dataclass(frozen=True)
class Release:
    version: str
    size: int
    sha256: str


class Stopped(Exception):
    """The program ends while it is loading."""


def page(version: str) -> str:
    return f"{PAGE}/tag/v{version}"


def number(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split("."))) if _VERSION.fullmatch(version) else ()


def is_newer(version: str, than: str) -> bool:
    return bool(number(version)) and number(version) > number(than)


def allowed(scheme: str, host: str) -> bool:
    return scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


def latest() -> Release:
    """The newest release. OSError if it cannot be found out."""
    data = bytearray()
    web.fetch(f"{PAGE}/latest/download/{MANIFEST}", data.extend, limit=20_000, allowed=allowed)
    return read_manifest(bytes(data))


def read_manifest(data: bytes) -> Release:
    try:
        values = json.loads(data.decode("utf-8-sig"))
        release = Release(values["version"], values["size"], values["sha256"].lower())
        ok = (
            number(release.version)
            and type(release.size) is int and 0 < release.size <= MAX_BYTES
            and re.fullmatch(r"[0-9a-f]{64}", release.sha256)
        )  # fmt: skip
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise OSError("unreadable update information") from error
    if not ok:
        raise OSError("unusable update information")
    return release


# ------------------------------------------------------------------ on this computer
def stage(data: Path, release: Release, stopped: Callable[[], bool] = lambda: False) -> Path:
    """Load and unpack a release below ``data``. Returns the program folder in it."""
    done = data / "updates" / release.version
    if _complete(done, release.version):
        return done / "PDFUnleashed"
    part = done.with_name(f"{release.version}.part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True, exist_ok=True)
    try:
        archive = part / ARCHIVE
        digest, size = hashlib.sha256(), 0
        with archive.open("wb") as file:

            def take(piece: bytes) -> None:
                nonlocal size
                if stopped():
                    raise Stopped
                size += len(piece)
                digest.update(piece)
                file.write(piece)

            web.fetch(f"{PAGE}/download/v{release.version}/{ARCHIVE}", take,
                      limit=release.size, allowed=allowed)  # fmt: skip
        if size != release.size or digest.hexdigest() != release.sha256:
            raise OSError("the download is damaged")
        _unpack(archive, part, stopped)
        archive.unlink()
        if not _complete(part, release.version):
            raise OSError("not the program that was announced")
        shutil.rmtree(done, ignore_errors=True)
        part.rename(done)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    return done / "PDFUnleashed"


def _unpack(archive: Path, folder: Path, stopped: Callable[[], bool]) -> None:
    top = folder.resolve()
    try:
        with zipfile.ZipFile(archive) as file:
            entries = file.infolist()
            if sum(e.file_size for e in entries) > MAX_UNPACKED:
                raise OSError("unpacks to more than expected")
            for entry in entries:
                if stopped():
                    raise Stopped
                if not (top / entry.filename).resolve().is_relative_to(top):
                    raise OSError("unexpected path in the archive")
                file.extract(entry, top)
    except zipfile.BadZipFile as error:
        raise OSError("unreadable archive") from error


def _complete(folder: Path, version: str) -> bool:
    root = folder / "PDFUnleashed"
    return (
        (root / setup.STARTER).is_file()
        and (root / "app" / "pdfunleashed" / "app.py").is_file()
        and setup.version(root) == version
    )


def waiting(data: Path, current: str) -> tuple[str, Path] | None:
    """The newest version that is loaded but not installed yet. Tidies up all others."""
    try:
        folders = [f for f in (data / "updates").iterdir() if f.is_dir()]
    except OSError:
        return None
    good = [f for f in folders if is_newer(f.name, current) and _complete(f, f.name)]
    best = max(good, key=lambda f: number(f.name), default=None)
    for folder in folders:
        if folder != best:
            shutil.rmtree(folder, ignore_errors=True)
    return (best.name, best / "PDFUnleashed") if best else None


def install_when_closed(root: Path, *, restart: bool = False, files: Iterable[Path] = ()) -> None:
    """Install the loaded program as soon as this process, the running one, has ended."""
    command = [root / setup.STARTER, *setup.MODULE, "--install", "--wait", str(os.getpid())]
    if here := setup.portable_root():  # same folder and choices as the copy it replaces
        command += ["--same-as", str(here)]
    if restart:
        command += ["--restart", *map(str, files)]
    with contextlib.suppress(OSError):
        subprocess.Popen(
            command, cwd=os.environ["SYSTEMROOT"], close_fds=True,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )  # fmt: skip
