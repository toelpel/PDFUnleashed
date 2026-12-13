"""Keep the translation catalogues in step with the code (see src/pdfunleashed/ui/i18n.py).

    uv run python scripts/i18n.py collect [recorded.jsonl ...]   add new texts, empty
    uv run python scripts/i18n.py check                           what is missing or wrong
    uv run python scripts/i18n.py missing fr > todo.json          the texts still to translate
    uv run python scripts/i18n.py fill fr done.json               take translations in

Texts are found in the code (``self.tr("…")``, ``tr("…")``, ``translate("Context", "…")``, the
command list, and the messages of the PDF worker) and, for texts passed in variables, in the
lists written while the tests run with PDFUNLEASHED_I18N_RECORD set.
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src" / "pdfunleashed"
CATALOGUES = SOURCE / "resources" / "i18n"
LANGUAGES = ("fr", "it", "en")
_FIELD = re.compile(r"\{\w*\}")
_WORKER_CALLS = {"PdfError": 1, "EditRefused": 0, "_change": 0, "worker_text": 0}


def _text(node) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _module_context(tree: ast.Module) -> str | None:
    """The context of a module's own ``tr(text)``: translate("Context", text)."""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "tr":
            for call in ast.walk(node):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "translate" and call.args):  # fmt: skip
                    return _text(call.args[0])
    return None


def _found_in(path: Path, found: set[tuple[str, str]], loose: list[str]) -> None:
    tree = ast.parse(path.read_text("utf-8"))
    own = _module_context(tree)
    for node in tree.body:  # ``from .dialogs import tr``
        if (
            isinstance(node, ast.ImportFrom)
            and node.level
            and any(a.name == "tr" for a in node.names)
        ):
            other = path.parent / f"{node.module}.py"
            if other.exists():
                own = _module_context(ast.parse(other.read_text("utf-8")))
    worker = "infrastructure" in path.parts or "domain" in path.parts

    def visit(node, cls: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            visit(child, child.name if isinstance(child, ast.ClassDef) else cls)
        if not isinstance(node, ast.Call):
            return
        f, args = node.func, node.args
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        where = f"{path.relative_to(ROOT)}:{node.lineno}"
        if name == "tr" and args:
            if isinstance(f, ast.Attribute) and cls:
                context = cls
            elif isinstance(f, ast.Name) and own:
                context = own
            else:
                return
            if (t := _text(args[0])) is not None:
                found.add((context, t))
            elif isinstance(args[0], ast.JoinedStr):
                loose.append(f"{where}: f-string in tr()")
        elif name == "translate" and len(args) >= 2:
            context, t = _text(args[0]), _text(args[1])
            if context and t is not None:
                found.add((context, t))
        elif name in _WORKER_CALLS and (worker or name == "worker_text"):
            at = _WORKER_CALLS[name]
            if len(args) > at and (t := _text(args[at])):
                found.add(("Worker", t))
            elif len(args) > at and isinstance(args[at], ast.JoinedStr):
                loose.append(f"{where}: f-string in {name}()")
        elif name == "Spec" and path.name == "actions.py":
            if args and (t := _text(args[0])):
                found.add(("Actions", t))
            for kw in node.keywords:
                if kw.arg == "short" and (t := _text(kw.value)):
                    found.add(("Actions", t))

    visit(tree, None)
    if path.name == "tips.py":
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for value in node.values:
                    if (t := _text(value)) is not None:
                        found.add(("Actions", t))


def collect_code() -> tuple[set[tuple[str, str]], list[str]]:
    found: set[tuple[str, str]] = set()
    loose: list[str] = []
    for path in sorted(SOURCE.rglob("*.py")):
        _found_in(path, found, loose)
    return {(c, t) for c, t in found if t.strip()}, loose


def _recorded(paths: list[Path]) -> set[tuple[str, str]]:
    out = set()
    for path in paths:
        for line in path.read_text("utf-8").splitlines():
            context, text = json.loads(line)
            # Qt's own contexts (QFileDialog, QShortcut …) come with Qt's translations.
            if not re.match(r"Q[A-Z]", context) and text.strip():
                out.add((context, text))
    return out


def load(code: str) -> dict[str, dict[str, str]]:
    path = CATALOGUES / f"{code}.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def save(code: str, catalogue: dict[str, dict[str, str]]) -> None:
    ordered = {c: dict(sorted(catalogue[c].items())) for c in sorted(catalogue)}
    CATALOGUES.mkdir(parents=True, exist_ok=True)
    text = json.dumps(ordered, ensure_ascii=False, indent=1) + "\n"
    (CATALOGUES / f"{code}.json").write_text(text, "utf-8", newline="\n")


def problems(source: str, text: str) -> list[str]:
    """What a translation must keep: placeholders, an accelerator, the ellipsis of a dialog."""
    out = []
    if sorted(_FIELD.findall(source)) != sorted(_FIELD.findall(text)):
        out.append("placeholders")
    if ("&" in source.replace("&&", "")) != ("&" in text.replace("&&", "")):
        out.append("accelerator")
    if source.endswith("…") != text.endswith("…"):
        out.append("ellipsis")
    if "ß" in text:
        out.append("ß")
    return out


def main(argv: list[str]) -> int:
    command = argv[0] if argv else "check"
    if command == "collect":
        found, loose = collect_code()
        found |= _recorded([Path(p) for p in argv[1:]])
        for line in loose:
            print("not translatable:", line)
        for code in LANGUAGES:
            catalogue = load(code)
            for context, text in found:
                catalogue.setdefault(context, {}).setdefault(text, "")
            save(code, catalogue)
        print(f"{len(found)} texts")
        return 0
    if command == "missing":
        catalogue = load(argv[1])
        todo = {c: {s: "" for s, t in texts.items() if not t} for c, texts in catalogue.items()}
        print(json.dumps({c: t for c, t in todo.items() if t}, ensure_ascii=False, indent=1))
        return 0
    if command == "fill":
        catalogue = load(argv[1])
        done = json.loads(Path(argv[2]).read_text("utf-8"))
        for context, texts in done.items():
            for source, text in texts.items():
                if context in catalogue and source in catalogue[context] and text:
                    catalogue[context][source] = text
        save(argv[1], catalogue)
        return 0
    failed = 0
    for code in LANGUAGES:
        catalogue = load(code)
        texts = [(c, s, t) for c, items in catalogue.items() for s, t in items.items()]
        missing = sum(1 for *_, t in texts if not t)
        wrong = [(c, s, p) for c, s, t in texts if t for p in problems(s, t)]
        print(f"{code}: {len(texts)} texts, {missing} missing, {len(wrong)} problems")
        for c, s, p in wrong[:20]:
            print(f"  {p}: [{c}] {s!r}")
        failed += len(wrong)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
