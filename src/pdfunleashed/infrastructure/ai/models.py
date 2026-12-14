"""The local AI models: which there are, whether they are here, loading and removing them (ADR-0012).

Nothing is loaded unless the person asks for it. Each file comes from a fixed revision on Hugging
Face, over HTTPS, and must have the size and SHA-256 written in ``models.json``.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pdfunleashed.infrastructure import web

MANIFEST = json.loads((Path(__file__).with_name("models.json")).read_text("utf-8"))
NAMES = tuple(MANIFEST)
HOSTS = ("huggingface.co",)
DONE = "complete"


class Stopped(Exception):
    """Loading was stopped by the person."""


@dataclass(frozen=True)
class Model:
    name: str
    folder: Path

    @property
    def spec(self) -> dict:
        return MANIFEST[self.name]

    @property
    def size(self) -> int:
        return sum(f["size"] for f in self.spec["files"].values())

    @property
    def installed(self) -> bool:
        """Complete: every file there with its size, checked when it was loaded."""
        if not (self.folder / DONE).is_file():
            return False
        return all(
            (self.folder / name).is_file() and (self.folder / name).stat().st_size == f["size"]
            for name, f in self.spec["files"].items()
        )

    def path(self, name: str) -> Path:
        return self.folder / name


def model(data: Path, name: str) -> Model:
    return Model(name, data / "models" / name)


def allowed(scheme: str, host: str) -> bool:
    return scheme == "https" and (host in HOSTS or host.endswith(".hf.co"))


def url(spec: dict, path: str) -> str:
    return f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{path}"


def local(folder: Path, target: Model):
    """A ``fetch`` that reads the files from ``folder/<name>/`` instead of the internet, for
    computers without it; they are checked just the same."""
    places = {url(target.spec, f["path"]): folder / target.name / name
              for name, f in target.spec["files"].items()}  # fmt: skip

    def fetch(address: str, take, limit: int = 0, allowed=None) -> None:
        with places[address].open("rb") as source:
            while piece := source.read(1 << 20):
                take(piece)

    return fetch


def install(
    target: Model,
    progress: Callable[[int, int], None] = lambda _done, _total: None,
    stopped: Callable[[], bool] = lambda: False,
    fetch=web.fetch,
) -> None:
    """Load every file of ``target``; raises OSError or Stopped, and leaves nothing half done."""
    spec, total, done = target.spec, target.size, 0
    part = target.folder.with_name(target.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    try:
        for name, f in spec["files"].items():
            digest, size = hashlib.sha256(), 0
            with (part / name).open("wb") as out:

                def take(piece: bytes, out=out, digest=digest) -> None:
                    nonlocal size, done
                    if stopped():
                        raise Stopped
                    out.write(piece)
                    digest.update(piece)
                    size += len(piece)
                    done += len(piece)
                    progress(done, total)

                fetch(url(spec, f["path"]), take, limit=f["size"], allowed=allowed)
            if size != f["size"] or digest.hexdigest() != f["sha256"]:
                raise OSError(f"{name}: not the expected file")
        (part / DONE).write_text(spec["revision"], "utf-8")
        shutil.rmtree(target.folder, ignore_errors=True)
        os.replace(part, target.folder)
    finally:
        shutil.rmtree(part, ignore_errors=True)


def remove(target: Model) -> None:
    shutil.rmtree(target.folder, ignore_errors=True)
