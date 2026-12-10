"""User settings as one small JSON file. Unreadable settings fall back to the defaults."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

MAX_RECENT = 10
_DEFAULTS = {"theme": "system", "recent": [], "sidebar": True, "continuous": True, "signature": []}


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
        self["recent"] = [str(p) for p in [path, *others]][:MAX_RECENT]

    def remove_recent(self, path: Path) -> None:
        self["recent"] = [str(r) for r in self.recent if r != path]
