"""User settings as one small JSON file. Unreadable settings fall back to the defaults."""

from __future__ import annotations

import contextlib
import json
import os
from datetime import datetime
from pathlib import Path

MAX_RECENT = 10
_DEFAULTS = {"theme": "system", "recent": [], "sidebar": True, "continuous": True, "signature": [],
             "pinned": [], "asked": False, "opened": {}}  # fmt: skip


class Settings:
    def __init__(self, path: Path):
        self._path = path
        self._values = dict(_DEFAULTS)
        with contextlib.suppress(OSError, ValueError, AttributeError):
            stored = json.loads(path.read_text("utf-8"))
            for key, default in _DEFAULTS.items():
                if isinstance(stored.get(key), type(default)):
                    self._values[key] = stored[key]

    def __getitem__(self, key: str):
        return self._values[key]

    def __setitem__(self, key: str, value) -> None:
        if key not in _DEFAULTS:
            raise KeyError(key)
        self._values[key] = value
        with contextlib.suppress(OSError):  # a convenience, never a reason to fail
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._values, ensure_ascii=False, indent=1), "utf-8")
            os.replace(tmp, self._path)

    @property
    def recent(self) -> list[Path]:
        return [Path(p) for p in self["recent"] if isinstance(p, str)]

    def add_recent(self, path: Path) -> None:
        others = [r for r in self.recent if r != path]
        pinned = [r for r in others if str(r) in self["pinned"]]
        rest = [r for r in others if r not in pinned][: MAX_RECENT - 1]
        self["recent"] = [str(p) for p in [path, *pinned, *rest]]
        times = {**self["opened"], str(path): datetime.now().isoformat(timespec="seconds")}
        self["opened"] = {k: v for k, v in times.items() if k in self["recent"]}

    def opened(self, path: Path) -> datetime | None:
        try:
            return datetime.fromisoformat(self["opened"][str(path)])
        except KeyError, TypeError, ValueError:
            return None

    def pin(self, path: Path, on: bool) -> None:
        others = [p for p in self["pinned"] if p != str(path)]
        self["pinned"] = [*others, str(path)] if on else others

    def remove_recent(self, path: Path) -> None:
        self["recent"] = [str(r) for r in self.recent if r != path]
