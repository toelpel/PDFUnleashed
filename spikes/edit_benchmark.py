"""How long editing takes in a large document (PRD 9): ``edit_benchmark.py PDF``."""

import sys
import tempfile
import time
from pathlib import Path

from pdfunleashed.infrastructure.pdf.engine import PdfEngine


def main(pdf: Path) -> None:
    engine = PdfEngine()

    def timed(name, fn):
        start = time.perf_counter()
        result = fn()
        print(f"{name:28} {time.perf_counter() - start:6.2f} s")
        return result

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        timed("open", lambda: engine.open("a", str(pdf), str(Path(tmp) / "w")))
        page = engine._doc("a").doc.page_count // 2
        content = timed("contents", lambda: engine.contents("a", page))
        print({k: len(v) for k, v in content.items() if isinstance(v, list)})
        item = {"type": "text", "text": "Neuer Text", "box": [60, 20, 260, 50]}
        for _ in range(3):
            timed(
                "add text",
                lambda: engine.change(
                    "a", "edit", page=page, action="add", args={"objects": [dict(item)]}
                ),
            )
        timed(
            "preview",
            lambda: engine.preview("a", page, "add", {"objects": [dict(item)]}, 1.5),
        )
        line = next(x for x in engine.text("a", page) if x["t"].startswith("Seite"))
        word = line["t"].split()[0]
        x, y = line["r"][0][:2]
        timed(
            "edit existing text",
            lambda: engine.change(
                "a", "edit", page=page, action="text",
                args={"needle": word, "replacement": "Seide", "x": x, "y": y},
            ),
        )  # fmt: skip
        timed("rotate 1", lambda: engine.change("a", "rotate", pages=[page], degrees=90))
        timed("undo", lambda: engine.change("a", "undo"))
        items = [
            {"place": "bc", "text": "{seite}", "size": 10, "margin": 20, "family": "sans",
             "bold": False, "color": "#000000", "opacity": 1}
        ]  # fmt: skip
        timed(
            "page numbers, all pages",
            lambda: engine.change(
                "a", "repeat", pages=list(range(page * 2)), role="number", items=items
            ),
        )
        timed("undo", lambda: engine.change("a", "undo"))
        timed("save as", lambda: engine.save("a", str(Path(tmp) / "out.pdf")))
        engine.close("a")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
