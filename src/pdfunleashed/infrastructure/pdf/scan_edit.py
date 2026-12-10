"""Changing a recognised line of a scan (PRD O04).

The old letters are really removed from the picture and the paper behind them is rebuilt; the new
text is real text in the most similar bundled font. That is an approximation, so anything but
clear letters on calm paper is refused.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

import pymupdf

from pdfunleashed.domain.geometry import Matrix

from . import fonts, images
from .errors import PdfError
from .objects import BASELINE, LINE_HEIGHT, PageContent, pdf_to_page
from .resources import set_resource

MIN_CONTRAST, MAX_NOISE, MAX_INK = 28, 30, 0.5
# Saving a JPEG again with its own tables shifts other pixels by a hair.
TOLERANCE = 8


class _Refused(PdfError):
    def __init__(self, message: str):
        super().__init__("refused", message)


@dataclass
class _Line:
    """Where the old line is, in points of the frame in which it was recognised."""

    text: str
    x: float  # start of the ink on the baseline
    y: float
    width: float
    angle: float  # radians
    size: float
    family: str
    bold: bool
    colour: str


def lines(words: list[dict]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for word in words:
        out.setdefault(word["l"], []).append(word)
    return out


def quad(words: list[dict]) -> list:
    """Corners of a line, clockwise from top left."""
    return [words[0]["q"][0], words[-1]["q"][1], words[-1]["q"][2], words[0]["q"][3]]


def edit_line(
    doc: pymupdf.Document,
    pno: int,
    line: int,
    text: str,
    family: str | None = None,
    bold: bool | None = None,
) -> dict:
    from .page_edit import _guarded

    content = PageContent.load(doc, pno)
    layer = next((o for o in content.objects if o["type"] == "ocr"), None)
    words = lines(layer["words"]).get(line) if layer else None
    if not words:
        raise PdfError("no_object", "Diese Zeile gibt es nicht mehr.")
    text = " ".join(text.split())
    corners = quad(words)
    to_page = content.to_page(layer)
    spots = [to_page.apply(*p) for p in corners]
    hit = _picture(content, spots)
    to_user = pdf_to_page(doc[pno]).inverted()
    inverse = hit.ctm.inverted()
    unit = [inverse.apply(*to_user.apply(*p)) for p in spots]
    xref = next(i[0] for i in doc[pno].get_images(full=True) if i[7] == hit.name)
    picture, info = _decode(doc, xref)
    h, w = picture.shape[:2]
    pixels = [(x * w, (1 - y) * h) for x, y in unit]
    old = " ".join(w["t"] for w in words)
    pixels, found = _measure(picture, pixels, corners, old)
    if family:
        found.family = family
    if bold is not None:
        found.bold = bold
    cleaned = _clean(picture, pixels)
    made: list[str] = []

    def change() -> list:
        rest = [w for w in layer["words"] if w["l"] != line]
        others = [to_page.apply_rect(_bounds(w["q"])) for w in rest]  # must not be covered
        new = _encode(doc, xref, cleaned, info)
        name = f"PSI{new}"
        set_resource(doc, content.xref, "XObject", name, f"{new} 0 R")
        images._rewrite(content, hit, f"/{name} Do".encode())
        content.forget_image(hit.name)
        content.put({**layer, "words": rest}) if rest else content.remove(layer["id"])
        # Compressing a JPEG again may touch the blocks around the letters.
        pad = 24 * max(math.dist(spots[0], spots[1]) / math.dist(pixels[0], pixels[1]), 0.05)
        x0, y0, x1, y1 = _bounds(spots)
        areas = [[x0 - pad, y0 - pad, x1 + pad, y1 + pad]]
        if text:
            obj = content.put(_text_object(text, found, layer["m"]))
            made.append(obj["id"])
            covered = content.to_page(obj).apply_rect(tuple(obj["box"]))
            page = doc[pno].cropbox
            if covered[2] > page.width + 1 or covered[0] < -1 or any(
                _overlap(covered, o) for o in others if not _overlap((x0, y0, x1, y1), o)
            ):  # fmt: skip
                raise _Refused("Der neue Text ist zu lang und würde anderes überdecken.")
            areas.append(list(content.bounds(obj)))
        return areas

    _guarded(doc, pno, content, change, tolerance=TOLERANCE)
    return {"made": made}


def _text_object(text: str, line: _Line, frame: list[float]) -> dict:
    top = line.y - BASELINE * line.size
    m = Matrix(*frame)
    if abs(line.angle) > math.radians(0.25):
        c, s = math.cos(line.angle), math.sin(line.angle)
        x, y = line.x, line.y
        m = Matrix(c, s, -s, c, x - c * x + s * y, y - s * x - c * y).then(m)
    return {
        "type": "text", "text": text, "fit": True, "size": round(line.size, 2),
        "box": [line.x, top, line.x + line.width, top + line.size * LINE_HEIGHT],
        "family": line.family, "bold": line.bold, "color": line.colour,
        "m": [m.a, m.b, m.c, m.d, m.e, m.f],
    }  # fmt: skip


def _bounds(points) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a, b) -> bool:
    """More than a touch, as lines of a page usually overlap by a little."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w > 1 and h > 0.4 * min(a[3] - a[1], b[3] - b[1])


def _picture(content: PageContent, spots) -> images.Occurrence:
    to_page = pdf_to_page(content.doc[content.pno])
    x0, y0, x1, y1 = _bounds(spots)
    for hit in reversed(images.find_images(content)):
        a0, b0, a1, b1 = hit.ctm.then(to_page).apply_rect((0, 0, 1, 1))
        if a0 <= (x0 + x1) / 2 <= a1 and b0 <= (y0 + y1) / 2 <= b1:
            return hit
    raise _Refused("An dieser Stelle ist kein Bild, das sich ändern lässt.")


# ------------------------------------------------------------------ pictures
def _decode(doc: pymupdf.Document, xref: int):
    """The picture as an array, and what is needed to store it again."""
    try:
        import numpy as np
        from PIL import Image, JpegImagePlugin
    except ImportError as exc:
        raise PdfError("ocr_missing", "Dafür braucht es die Texterkennung.") from exc
    if doc.xref_get_key(xref, "ImageMask")[1] == "true":
        raise _Refused("Dieses Bild lässt sich nicht ändern.")
    raw = doc.extract_image(xref)
    info: dict = {"kind": "raw"}
    try:
        image = Image.open(io.BytesIO(raw["image"]))
        image.load()
    except Exception:  # a format Pillow does not know: let MuPDF decode it
        pix = pymupdf.Pixmap(doc, xref)
        if pix.colorspace is None or pix.colorspace.n not in (1, 3):
            raise _Refused("Die Farben dieses Bildes werden nicht unterstützt.") from None
        pix = pymupdf.Pixmap(pix, 0) if pix.alpha else pix
        image = Image.frombytes("L" if pix.n == 1 else "RGB", (pix.w, pix.h), pix.samples)
    if raw["ext"] == "jpeg" and image.mode in ("L", "RGB"):
        info = {"kind": "jpeg", "tables": image.quantization,
                "sampling": JpegImagePlugin.get_sampling(image)}  # fmt: skip
    elif image.mode == "1":
        info = {"kind": "bits"}
        image = image.convert("L")
    elif image.mode == "P":
        image = image.convert("RGB")
    if image.mode not in ("L", "RGB"):
        raise _Refused("Die Farben dieses Bildes werden nicht unterstützt.")
    return np.array(image), info


def _encode(doc: pymupdf.Document, source: int, picture, info: dict) -> int:
    from PIL import Image

    new = doc.get_new_xref()
    doc.update_object(new, doc.xref_object(source, compressed=True))
    image = Image.fromarray(picture)
    if info["kind"] == "jpeg":
        out = io.BytesIO()
        options = {"subsampling": info["sampling"]} if info["sampling"] >= 0 else {}
        image.save(out, "JPEG", qtables=info["tables"], **options)
        doc.update_stream(new, out.getvalue(), compress=False)
        doc.xref_set_key(new, "Filter", "/DCTDecode")
    else:
        bits = info["kind"] == "bits"
        data = image.point(lambda v: 255 * (v > 127)).convert("1") if bits else image
        doc.update_stream(new, data.tobytes())
        doc.xref_set_key(new, "BitsPerComponent", "1" if bits else "8")
        own = doc.xref_get_key(source, "ColorSpace")[1]
        count = 1 if image.mode == "L" else 3
        if (
            bits
            or own not in ("/DeviceGray", "/DeviceRGB")
            or (own == "/DeviceGray") != (count == 1)
        ):
            doc.xref_set_key(new, "ColorSpace", "/DeviceGray" if count == 1 else "/DeviceRGB")
        doc.xref_set_key(new, "Decode", "null")
    doc.xref_set_key(new, "DecodeParms", "null")
    return new


# ------------------------------------------------------------------ letters and paper
def _grey(picture):
    import cv2

    return cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY) if picture.ndim == 3 else picture


def _ink(grey, height: float):
    """Mask of the letters in a patch; refuses what is not clear letters on calm paper."""
    import cv2
    import numpy as np

    smooth = cv2.GaussianBlur(grey, (0, 0), max(0.6, height * 0.02))
    light = np.median(smooth) >= 128
    work = smooth if light else 255 - smooth
    _, ink = cv2.threshold(work, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    ink = ink > 0
    if not ink.any() or ink.all() or ink.mean() > MAX_INK:
        raise _Refused("Hier ist kein klarer Text auf ruhigem Grund.")
    contrast = float(work[~ink].mean()) - float(work[ink].mean())
    noise = float(work[~ink].std())
    if contrast < MIN_CONTRAST or noise > MAX_NOISE or noise > contrast * 0.6:
        raise _Refused("Hier ist kein klarer Text auf ruhigem Grund.")
    return ink, light


def _straight(picture, pixels, pad: float):
    """The line cut out upright, and the matrix from picture to patch."""
    import cv2
    import numpy as np

    (ax, ay), (bx, by), _, (dx, dy) = pixels
    width, height = math.dist((ax, ay), (bx, by)), math.dist((ax, ay), (dx, dy))
    ux, uy = (bx - ax) / width, (by - ay) / width
    vx, vy = (dx - ax) / height, (dy - ay) / height
    m = np.linalg.inv(np.array([
        [ux, vx, ax - pad * (ux + vx)], [uy, vy, ay - pad * (uy + vy)], [0, 0, 1],
    ]))[:2]  # fmt: skip
    size = round(width + 2 * pad), round(height + 2 * pad)
    patch = cv2.warpAffine(picture, m, size, flags=cv2.INTER_LINEAR,
                           borderMode=cv2.BORDER_REPLICATE)  # fmt: skip
    return patch, m, (width, height)


def _measure(picture, pixels, corners, text: str) -> tuple[list, _Line]:
    import numpy as np

    pad = round(0.5 * math.dist(pixels[0], pixels[3]))
    patch, _, (width, height) = _straight(picture, pixels, pad)
    patch = patch[pad : patch.shape[0] - pad]
    grey = _grey(patch)
    ink, _ = _ink(grey, height)
    # The recogniser cuts words tightly; follow the letters a little beyond its box.
    first, last = pad, ink.shape[1] - pad
    marked, gap = ink.sum(axis=0) >= max(1, 0.06 * height), max(1, round(0.12 * height))
    while first > 0 and marked[max(0, first - gap) : first].any():
        first -= 1
    while last < len(marked) and marked[last : last + gap].any():
        last += 1
    ink[:, :first] = ink[:, last:] = False
    rows, columns = ink.sum(axis=1), ink.sum(axis=0)
    if (rows > 0.85 * ink.shape[1]).any() or (columns > 0.97 * ink.shape[0]).any():
        raise _Refused("Durch diesen Text läuft eine Linie.")
    # Specks at the edge are not letters.
    used = np.flatnonzero(columns >= max(1, 0.06 * height))
    if len(used) == 0:
        raise _Refused("Hier ist kein klarer Text auf ruhigem Grund.")
    # Descenders have little ink, so the baseline is the last row with a lot of it.
    base = int(np.flatnonzero(rows >= 0.3 * rows.max())[-1]) + 1
    left, right = int(used[0]) - pad, int(used[-1]) + 1 - pad
    per_px = math.dist(corners[0], corners[1]) / width
    (ax, ay), (bx, by), _, (dx, dy) = corners
    angle = math.atan2(by - ay, bx - ax)
    down = math.dist((ax, ay), (dx, dy)) / height
    ux, uy = math.cos(angle), math.sin(angle)
    x = ax + ux * left * per_px - uy * base * down
    y = ay + uy * left * per_px + ux * base * down
    family, bold = _similar(ink, text, left + pad, right + pad, base)
    unit = fonts.font(fonts.font_code(family, bold)).text_length(text, 1)
    ink_width = (right - left) * per_px
    size = ink_width / unit
    full = math.dist((ax, ay), (dx, dy))
    if not 0.35 * full <= size <= 1.4 * full:
        size = 0.75 * full
    strong = grey <= np.percentile(grey[ink], 20)
    if grey[ink].mean() > grey[~ink].mean():
        strong = grey >= np.percentile(grey[ink], 80)
    colours = patch.reshape(*grey.shape, -1)[strong & ink]
    middle = np.median(colours, axis=0).astype(int) if len(colours) else np.array([0])
    r, g, b = (list(middle) * 3)[:3]
    across = [(pixels[1][k] - pixels[0][k]) / width for k in (0, 1)]
    ends = [
        (min(0, left), 0),
        (max(0, right - width), 1),
        (max(0, right - width), 2),
        (min(0, left), 3),
    ]
    wide = [tuple(pixels[i][k] + by_px * across[k] for k in (0, 1)) for by_px, i in ends]
    return wide, _Line(text, x, y, ink_width, angle, size, family, bold, f"#{r:02x}{g:02x}{b:02x}")


def _similar(ink, text: str, left: int, right: int, base: int) -> tuple[str, bool]:
    """The bundled font whose letters lie best over the ones in the scan."""
    import cv2
    import numpy as np

    target = cv2.GaussianBlur(ink.astype(np.float32), (0, 0), max(1.0, ink.shape[0] * 0.04))
    best = (-1.0, "sans", False)
    for family in ("sans", "serif", "mono"):
        for bold in (False, True):
            f = fonts.font(fonts.font_code(family, bold))
            if any(not f.has_glyph(ord(c)) for c in text):
                continue
            size = (right - left) / f.text_length(text, 1)
            doc = pymupdf.open()
            page = doc.new_page(width=ink.shape[1], height=ink.shape[0])
            writer = pymupdf.TextWriter(page.rect)
            writer.append((left, base), text, font=f, fontsize=size)
            writer.write_text(page)
            pix = page.get_pixmap(colorspace=pymupdf.csGRAY)
            drawn = 255 - np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)
            drawn = drawn[:, : pix.w].astype(np.float32)
            if drawn.shape != target.shape:
                continue
            drawn = cv2.GaussianBlur(drawn, (0, 0), max(1.0, ink.shape[0] * 0.04))
            score = float(np.corrcoef(drawn.ravel(), target.ravel())[0, 1])
            if score - 0.03 * bold > best[0]:
                best = (score - 0.03 * bold, family, bold)
    return best[1], best[2]


def _clean(picture, pixels):
    """The picture without the letters inside the line; the paper continues behind them."""
    import cv2
    import numpy as np

    (ax, ay), _, _, (dx, dy) = pixels
    height = math.dist((ax, ay), (dx, dy))
    x0, y0, x1, y1 = _bounds(pixels)
    pad = max(6, round(height * 0.6))
    h, w = picture.shape[:2]
    x0, y0 = max(0, math.floor(x0) - pad), max(0, math.floor(y0) - pad)
    x1, y1 = min(w, math.ceil(x1) + pad), min(h, math.ceil(y1) + pad)
    out = picture.copy()
    patch = out[y0:y1, x0:x1]
    ink, _ = _ink(_grey(patch), height)
    grow = max(1, round(height * 0.07))
    ink = cv2.dilate(ink.astype(np.uint8), np.ones((2 * grow + 1,) * 2, np.uint8)) > 0
    inside = np.zeros(ink.shape, np.uint8)
    corners = np.array([[px - x0, py - y0] for px, py in pixels])
    centre = corners.mean(axis=0)
    corners = centre + (corners - centre) * (1 + 2 * grow / max(1.0, height))
    cv2.fillPoly(inside, [np.round(corners).astype(np.int32)], 1)
    old = ink & (inside > 0)
    paper = ~ink
    if paper.mean() < 0.25:
        raise _Refused("Hier ist zu wenig freie Fläche, um den Hintergrund nachzubilden.")
    layers = patch.reshape(*ink.shape, -1).astype(np.float32)
    sigma = max(2.0, height * 0.5)
    weight = cv2.GaussianBlur(paper.astype(np.float32), (0, 0), sigma) + 1e-3
    chance = np.random.default_rng(0)
    grain = chance.integers(0, int(paper.sum()), int(old.sum()))  # one for all colours
    for k in range(layers.shape[2]):
        layer = layers[:, :, k]
        ground = cv2.GaussianBlur(np.where(paper, layer, 0), (0, 0), sigma) / weight
        spare = (layer - ground)[paper]
        layer[old] = ground[old] + spare[grain]
    patch[:] = np.clip(np.round(layers), 0, 255).astype(np.uint8).reshape(patch.shape)
    return out
