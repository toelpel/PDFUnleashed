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


def _viewports(page: pymupdf.Page):
    get = mupdf.pdf_dict_gets
    ports = get(mupdf.pdf_page_from_fz_page(page.this).obj(), "VP")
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
            area = pymupdf.Rect(r.x0, r.y0, r.x1, r.y1) * page.transformation_matrix
        else:
            area = page.rect
        area.normalize()
        yield {
            "r": [round(v, 2) for v in area],
            "factor": scale.factor,
            "label": mupdf.pdf_to_text_string(get(measure, "R")).strip(),
        }
