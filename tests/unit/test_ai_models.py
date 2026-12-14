"""Loading the local AI models: only the pinned files, checked, nothing half done (ADR-0012)."""

import hashlib

import pytest

from pdfunleashed.infrastructure.ai import models


def fake_spec(monkeypatch, files: dict[str, bytes]):
    spec = {
        "model": "test/model", "license": "MIT", "repo": "test/model", "revision": "abc",
        "files": {name: {"path": f"onnx/{name}", "size": len(data),
                         "sha256": hashlib.sha256(data).hexdigest()}
                  for name, data in files.items()},
    }  # fmt: skip
    monkeypatch.setitem(models.MANIFEST, "test", spec)
    return spec


def serving(files: dict[str, bytes], wrong: str = ""):
    asked = []

    def fetch(url, take, *, limit, allowed):
        assert allowed("https", "huggingface.co") and not allowed("http", "huggingface.co")
        assert allowed("https", "us.aws.cdn.hf.co") and not allowed("https", "example.com")
        asked.append(url)
        name = url.rsplit("/", 1)[1]
        data = b"x" * len(files[name]) if name == wrong else files[name]
        assert len(data) <= limit
        for at in range(0, len(data), 3):
            take(data[at : at + 3])

    return fetch, asked


def test_loads_the_pinned_files_and_checks_them(monkeypatch, tmp_path):
    files = {"model.onnx": b"weights" * 10, "tokenizer.json": b"{}"}
    fake_spec(monkeypatch, files)
    target = models.model(tmp_path, "test")
    assert not target.installed and target.size == 72
    fetch, asked = serving(files)
    seen = []
    models.install(target, lambda done, total: seen.append((done, total)), fetch=fetch)
    assert target.installed and (target.folder / "model.onnx").read_bytes() == files["model.onnx"]
    assert asked == ["https://huggingface.co/test/model/resolve/abc/onnx/model.onnx",
                     "https://huggingface.co/test/model/resolve/abc/onnx/tokenizer.json"]  # fmt: skip
    assert seen[-1] == (72, 72)
    models.remove(target)
    assert not target.installed and not target.folder.exists()


def test_a_wrong_file_leaves_nothing(monkeypatch, tmp_path):
    files = {"model.onnx": b"weights", "tokenizer.json": b"{}"}
    fake_spec(monkeypatch, files)
    target = models.model(tmp_path, "test")
    fetch, _ = serving(files, wrong="tokenizer.json")
    with pytest.raises(OSError):
        models.install(target, fetch=fetch)
    assert not target.installed and list((tmp_path / "models").iterdir()) == []


def test_stopping_leaves_nothing(monkeypatch, tmp_path):
    files = {"model.onnx": b"weights" * 100}
    fake_spec(monkeypatch, files)
    target = models.model(tmp_path, "test")
    fetch, _ = serving(files)
    calls = {"n": 0}

    def stopped():
        calls["n"] += 1
        return calls["n"] > 5

    with pytest.raises(models.Stopped):
        models.install(target, stopped=stopped, fetch=fetch)
    assert list((tmp_path / "models").iterdir()) == []


def test_the_manifest_pins_every_file():
    for name in models.NAMES:
        spec = models.MANIFEST[name]
        assert len(spec["revision"]) == 40 and spec["license"] in ("MIT", "Apache-2.0")
        assert "tokenizer.json" in spec["files"]
        assert all(len(f["sha256"]) == 64 and f["size"] > 0 for f in spec["files"].values())
        assert all(n in models.NAMES for n in spec.get("needs", ()))


def test_a_model_comes_with_those_it_needs(tmp_path):
    from pdfunleashed.ui.local_ai import needed

    data = tmp_path / "data"
    assistant = models.model(data, "assistant")
    assert [m.name for m in needed(assistant)] == ["meaning", "assistant"]
    meaning = models.model(data, "meaning")
    meaning.folder.mkdir(parents=True)
    for name, f in meaning.spec["files"].items():
        with (meaning.folder / name).open("wb") as out:
            out.truncate(f["size"])  # sparse: as big as the real file, without its bytes
    (meaning.folder / models.DONE).write_text(meaning.spec["revision"], "utf-8")
    assert meaning.installed
    assert [m.name for m in needed(assistant)] == ["assistant"]
