"""Scales that drawing programs write into plans: viewports with a measure dictionary."""

from __future__ import annotations

import pymupdf
from pymupdf import mupdf

from ...domain.measure import Scale


def scales(page: pymupdf.Page) -> list[dict]:
    """Each area of the page with its own scale, in page space.

    ``factor`` is the scale as in :class:`Scale`; ``label`` is the plan's own text, such as
    «1 : 50», or empty. Viewports without a usable scale are left out.
    """
    try:
        found = list(_viewports(page))
    except (
        mupdf.FzErrorBase,
        RuntimeError,
        ValueError,
        TypeError,
    ):  # a broken dictionary only means: no scale
        return []
    return found


def _to_page_space(obj) -> pymupdf.Matrix:
    """From PDF coordinates to page space: from the crop box's top left, y down, unturned.

    ``page.transformation_matrix`` misses the crop box offset on turned pages.
    """
    get = mupdf.pdf_dict_get_inheritable
    media = mupdf.pdf_to_rect(get(obj, mupdf.pdf_new_name("MediaBox")))
    box = get(obj, mupdf.pdf_new_name("CropBox"))
    crop = mupdf.pdf_to_rect(box) if mupdf.pdf_is_array(box) else media
    x0, y1 = (
        max(min(crop.x0, crop.x1), min(media.x0, media.x1)),
        min(max(crop.y0, crop.y1), max(media.y0, media.y1)),
    )
    return pymupdf.Matrix(1, 0, 0, -1, -x0, y1)


def _viewports(page: pymupdf.Page):
    get = mupdf.pdf_dict_gets
    obj = mupdf.pdf_page_from_fz_page(page.this).obj()
    to_page = _to_page_space(obj)
    ports = get(obj, "VP")
    for i in range(mupdf.pdf_array_len(ports)):
        port = mupdf.pdf_array_get(ports, i)
        measure = get(port, "Measure")
        if mupdf.pdf_to_name(get(measure, "Subtype")) not in ("", "RL"):
            continue  # geospatial measures are not a scale
        first = mupdf.pdf_array_get(get(measure, "X"), 0)
        scale = Scale.from_pdf(
            mupdf.pdf_to_real(get(first, "C")), mupdf.pdf_to_text_string(get(first, "U"))
        )
        if scale is None:
            continue
        box = get(port, "BBox")
        if mupdf.pdf_is_array(box):
            r = mupdf.pdf_to_rect(box)
            area = pymupdf.Rect(r.x0, r.y0, r.x1, r.y1) * to_page
        else:
            area = pymupdf.Rect(-1e6, -1e6, 1e6, 1e6)  # the whole page
        area.normalize()
        yield {
            "r": [round(v, 2) for v in area],
            "factor": scale.factor,
            "label": mupdf.pdf_to_text_string(get(measure, "R")).strip(),
        }
