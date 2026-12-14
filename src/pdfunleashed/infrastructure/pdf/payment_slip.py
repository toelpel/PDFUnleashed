"""The payment part with receipt of a Swiss QR bill, drawn as vectors at the foot of an A4 page.

Layout and type sizes follow the SIX «Style Guide QR-bill». The finished code is read back from
the rendered page and compared module by module: a slip that would not scan is never saved.
"""

from __future__ import annotations

import pymupdf
import segno

from pdfunleashed.domain.payment_slip import TEXTS, Slip

from .errors import PdfError

MM = 72 / 25.4
A4 = (595.28, 841.89)
HEIGHT = 105 * MM
RECEIPT = 62 * MM
CUT_NOTE = 10  # points above the slip for «Vor der Einzahlung abzutrennen»
FONT, BOLD = "helv", "hebo"
BLACK = (0, 0, 0)


def is_a4(page: pymupdf.Page) -> bool:
    w, h = page.rect.width, page.rect.height
    return page.rotation == 0 and abs(w - A4[0]) < 3 and abs(h - A4[1]) < 3


def room(page: pymupdf.Page) -> bool:
    """Whether the foot of this A4 page is empty enough for the slip and its cut note."""
    if not is_a4(page):
        return False
    area = pymupdf.Rect(0, page.rect.height - HEIGHT - CUT_NOTE, page.rect.width, page.rect.height)
    if any(pymupdf.Rect(w[:4]).intersects(area) for w in page.get_text("words")):
        return False
    for d in page.get_drawings():
        r = d["rect"]
        white = d.get("fill") in ((1, 1, 1), (1.0, 1.0, 1.0)) and not d.get("color")
        if r.intersects(area) and not white:
            return False
    if any(pymupdf.Rect(i["bbox"]).intersects(area) for i in page.get_image_info()):
        return False
    return not any(a.rect.intersects(area) for a in page.annots()) and not any(
        w.rect.intersects(area) for w in page.widgets()
    )


def matrix(slip: Slip) -> list[list[bool]]:
    """The modules of the code: UTF-8 without ECI, error correction M, as SIX requires."""
    code = segno.make(slip.payload(), error="m", micro=False, boost_error=False,
                      encoding="utf-8", eci=False)  # fmt: skip
    return [[bool(v) for v in row] for row in code.matrix]


def draw(page: pymupdf.Page, slip: Slip) -> None:
    """Draw the slip at the foot of the page; :func:`room` must have said yes."""
    texts = TEXTS[slip.language]
    top = page.rect.height - HEIGHT
    width = page.rect.width
    shape = page.new_shape()
    # Where to cut, with the instruction above the line, outside the slip.
    shape.draw_line((0, top), (width, top))
    shape.draw_line((RECEIPT, top), (RECEIPT, page.rect.height))
    shape.finish(color=BLACK, width=0.5)
    shape.commit()
    note = texts["cut"]
    page.insert_text(((width - pymupdf.get_text_length(note, FONT, 7)) / 2, top - 3), note,
                     fontname=FONT, fontsize=7, color=BLACK)  # fmt: skip
    _receipt(page, slip, texts, top)
    _payment(page, slip, texts, top)
    _check(page, slip, _code_rect(top))


# ------------------------------------------------------------------ the two parts
# Heading, value and line height in points: as the style guide has them, then smaller, down to
# the smallest it allows, for long addresses.
RECEIPT_SIZES = ((6, 8, 9), (6, 7, 8))
PAYMENT_SIZES = ((8, 10, 11), (8, 9, 10), (7, 8, 9))


def _receipt(page, slip: Slip, texts: dict, top: float) -> None:
    x = 5 * MM
    right = RECEIPT - 5 * MM
    _text(page, x, top + 5 * MM + 11, texts["receipt"], BOLD, 11)
    blocks = [(texts["account"], [slip.iban_shown, *slip.payee.lines()])]
    if slip.reference:
        blocks.append((texts["reference"], [slip.reference_shown]))
    payer = (texts["payer"], slip.payer.lines()) if slip.payer else None
    blank = (texts["payer_blank"], 52 * MM, 20 * MM)
    amount_top = top + 68 * MM
    space = amount_top - 2 * MM
    _column(page, x, top + 12 * MM + 6, right - x, space, blocks, payer, blank, RECEIPT_SIZES)
    _text(page, x, amount_top + 6, texts["currency"], BOLD, 6)
    _text(page, x, amount_top + 6 + 11, slip.currency, FONT, 8)
    _text(page, x + 12 * MM, amount_top + 6, texts["amount"], BOLD, 6)
    if slip.amount:
        _text(page, x + 12 * MM, amount_top + 6 + 11, slip.amount_shown, FONT, 8)
    else:
        _corners(
            page, pymupdf.Rect(right - 30 * MM, amount_top + 8, right, amount_top + 8 + 10 * MM)
        )
    point = texts["point"]
    _text(page, right - pymupdf.get_text_length(point, BOLD, 6), top + 82 * MM + 6, point, BOLD, 6)


def _payment(page, slip: Slip, texts: dict, top: float) -> None:
    x = RECEIPT + 5 * MM
    _text(page, x, top + 5 * MM + 11, texts["payment"], BOLD, 11)
    _code(page, slip, _code_rect(top))
    amount_top = top + 68 * MM
    _text(page, x, amount_top + 8, texts["currency"], BOLD, 8)
    _text(page, x, amount_top + 8 + 13, slip.currency, FONT, 10)
    _text(page, x + 14 * MM, amount_top + 8, texts["amount"], BOLD, 8)
    if slip.amount:
        _text(page, x + 14 * MM, amount_top + 8 + 13, slip.amount_shown, FONT, 10)
    else:
        left = RECEIPT + 56 * MM - 40 * MM
        _corners(
            page, pymupdf.Rect(left, amount_top + 11, left + 40 * MM, amount_top + 11 + 15 * MM)
        )
    info = RECEIPT + 56 * MM
    blocks = [(texts["account"], [slip.iban_shown, *slip.payee.lines()])]
    if slip.reference:
        blocks.append((texts["reference"], [slip.reference_shown]))
    if slip.message:
        blocks.append((texts["info"], [slip.message]))
    payer = (texts["payer"], slip.payer.lines()) if slip.payer else None
    blank = (texts["payer_blank"], 65 * MM, 25 * MM)
    width = page.rect.width - 5 * MM - info
    bottom = top + HEIGHT - 5 * MM
    _column(page, info, top + 5 * MM + 8, width, bottom, blocks, payer, blank, PAYMENT_SIZES)


def _column(page, x, y, width, bottom, blocks, payer, blank, choices) -> None:
    """The headings and values of one part, in the largest type that fits above ``bottom``."""
    for sizes in choices:
        if _blocks(None, x, y, width, blocks, payer, blank, sizes) <= bottom:
            _blocks(page, x, y, width, blocks, payer, blank, sizes)
            return
    raise PdfError("qr_long", "Die Angaben sind zu lang für den Zahlteil. Kürzen Sie die "
                              "Mitteilung oder die Adressen.")  # fmt: skip


def _blocks(page, x, y, width, blocks, payer, blank, sizes) -> float:
    """Draw (or with no page, only measure); returns the lowest point used."""
    head, size, step = sizes
    for heading, values in [*blocks, *([payer] if payer else [])]:
        if page:
            _text(page, x, y, heading, BOLD, head)
        for value in values:
            for line in _wrap(value, width, size):
                y += step
                if page:
                    _text(page, x, y, line, FONT, size)
        y += step * 2
    if payer:
        return y - step * 2 + step / 3
    heading, w, h = blank
    if page:
        _text(page, x, y, heading, BOLD, head)
        _corners(page, pymupdf.Rect(x, y + head / 2, x + w, y + head / 2 + h))
    return y + head / 2 + h


def _code_rect(top: float) -> pymupdf.Rect:
    x, y = RECEIPT + 5 * MM, top + 17 * MM
    return pymupdf.Rect(x, y, x + 46 * MM, y + 46 * MM)


def _code(page, slip: Slip, rect: pymupdf.Rect) -> None:
    modules = matrix(slip)
    size = rect.width / len(modules)
    shape = page.new_shape()
    for row, line in enumerate(modules):
        col = 0
        while col < len(line):
            if not line[col]:
                col += 1
                continue
            end = col
            while end < len(line) and line[end]:
                end += 1
            y = rect.y0 + row * size
            shape.draw_rect(pymupdf.Rect(rect.x0 + col * size, y, rect.x0 + end * size, y + size))
            col = end
    shape.finish(fill=BLACK, color=None, width=0)
    # The Swiss cross: 7 mm, a white border round a black square with a white cross.
    c = (rect.tl + rect.br) / 2
    half = 3.5 * MM
    shape.draw_rect(pymupdf.Rect(c.x - half, c.y - half, c.x + half, c.y + half))
    shape.finish(fill=(1, 1, 1), color=None, width=0)
    s = 6 * MM
    shape.draw_rect(pymupdf.Rect(c.x - s / 2, c.y - s / 2, c.x + s / 2, c.y + s / 2))
    shape.finish(fill=BLACK, color=None, width=0)
    arm, span = s * 6 / 32, s * 20 / 32
    shape.draw_rect(pymupdf.Rect(c.x - arm / 2, c.y - span / 2, c.x + arm / 2, c.y + span / 2))
    shape.draw_rect(pymupdf.Rect(c.x - span / 2, c.y - arm / 2, c.x + span / 2, c.y + arm / 2))
    shape.finish(fill=(1, 1, 1), color=None, width=0)
    shape.commit()


# ------------------------------------------------------------------ helpers
def _text(page, x: float, y: float, text: str, font: str, size: float) -> None:
    page.insert_text((x, y), text, fontname=font, fontsize=size, color=BLACK)


def _wrap(text: str, width: float, size: float) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and pymupdf.get_text_length(trial, FONT, size) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return [*lines, line] if line else lines


def _corners(page, r: pymupdf.Rect) -> None:
    """The open box where the payer writes by hand."""
    n = 3 * MM
    shape = page.new_shape()
    for (cx, cy), (dx, dy) in (
        (r.tl, (1, 1)), (r.tr, (-1, 1)), (r.bl, (1, -1)), (r.br, (-1, -1)),
    ):  # fmt: skip
        shape.draw_polyline([(cx + dx * n, cy), (cx, cy), (cx, cy + dy * n)])
    shape.finish(color=BLACK, width=0.75, closePath=False)
    shape.commit()


def _check(page, slip: Slip, rect: pymupdf.Rect) -> None:
    """Read the code back from the drawn page, module by module, the cross left out."""
    modules = matrix(slip)
    n = len(modules)
    zoom = 8 * n / rect.width  # eight pixels per module
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect, colorspace=pymupdf.csGRAY)
    step = pix.width / n
    cross = range(int(n / 2 - 7 * n / 46 / 2) - 1, int(n / 2 + 7 * n / 46 / 2) + 2)
    for row in range(n):
        for col in range(n):
            if row in cross and col in cross:
                continue
            dark = pix.pixel(int((col + 0.5) * step), int((row + 0.5) * step))[0] < 128
            if dark != modules[row][col]:
                raise PdfError("qr_check", "Der QR-Code liess sich nicht sauber zeichnen.")
