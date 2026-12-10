"""A Word file with the content of a PDF. What is read is the same as for «Neu aufbauen».

The format (ECMA-376) is written directly: a handful of XML files in a ZIP archive.
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from collections.abc import Callable
from itertools import groupby
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pymupdf

from pdfunleashed.domain.reflow import Line, Piece, Run, body_size

from . import rebuild

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_PKG = "http://schemas.openxmlformats.org/package/2006"
_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_BULLET = re.compile(r"^\s*[•●▪■◦‣·*–—-]\s+")
EMU = 12700  # per point


def make(
    doc: pymupdf.Document, out: Path, pages: list[int], progress: Callable | None = None
) -> dict:
    """``doc`` is changed by this."""
    doc.select(pages)
    source, dropped, parts = rebuild.read(doc, {}, progress)
    lines = [x for p in source.pages for x in p if isinstance(x, Line)]
    body = body_size(lines) if lines else 11.0
    writer = _Writer(source, body, doc[0].rect)
    xml = "".join(writer.piece(p) for p in parts)
    writer.repeated(dropped)
    writer.save(out, xml, doc)
    return {"drawings": source.drawings, "scans": source.scans}


def _tag(name: str, value) -> str:
    return f'<w:{name} w:val="{value}"/>'


def _clean(text: str) -> str:
    return "".join(c if c >= " " else " " for c in text if c not in "­￾￿")


class _Writer:
    def __init__(self, source: rebuild.Source, body: float, page: pymupdf.Rect):
        self._source, self._body, self._page = source, body, page
        self._links: dict[str, str] = {}
        self._pictures: dict[str, str] = {}
        self._fixed = {"header": "", "footer": ""}
        self._broken = False
        self._shapes = 0
        edge = min(rebuild.MARGIN, 0.1 * min(page.width, page.height))
        self._edge, self._width = edge, page.width - 2 * edge

    # ------------------------------------------------------------ paragraphs
    def piece(self, p: Piece) -> str:
        if p.kind == "page":
            self._broken = True
            return ""
        before = "<w:pageBreakBefore/>" if self._broken else ""
        self._broken = False
        if p.kind == "table":
            return (f"<w:p><w:pPr>{before}</w:pPr></w:p>" if before else "") + self._table(p)
        if p.kind == "picture":
            return f"<w:p><w:pPr>{before}</w:pPr>{self._picture(p)}</w:p>"
        runs = p.runs
        look = before
        if p.kind == "heading":
            look = _tag("pStyle", f"Heading{p.level}") + before
        elif p.kind == "item":
            if m := _BULLET.match(p.text):
                runs = _without(runs, m.end())
                look = (
                    _tag("pStyle", "ListParagraph") + before
                    + f"<w:numPr>{_tag('ilvl', 0)}{_tag('numId', 1)}</w:numPr>"
                )  # fmt: skip
            else:
                look = _tag("pStyle", "ListParagraph") + before
        heading = p.kind == "heading"
        return f"<w:p><w:pPr>{look}</w:pPr>{self._runs(runs, heading)}</w:p>"

    def _runs(self, runs: list[Run], heading: bool) -> str:
        out = []
        for look, group in groupby(runs, key=lambda r: r._replace(text="")):
            text = _clean("".join(r.text for r in group))
            if not text:
                continue
            props = []
            if look.link:
                props.append(_tag("rStyle", "Hyperlink"))
            if look.mono:
                props.append('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>')
            if heading or look.bold:
                props.append("<w:b/>" if look.bold else '<w:b w:val="0"/>')
            if look.italic:
                props.append("<w:i/>")
            if look.colour and not look.link:
                props.append(_tag("color", look.colour[1:].upper()))
            if heading or abs(look.size - self._body) > 0.06 * self._body:
                props.append(_tag("sz", round(2 * look.size)))
            if look.raised:
                props.append(_tag("vertAlign", "superscript"))
            inner = f'<w:t xml:space="preserve">{escape(text)}</w:t>'
            run = f"<w:r><w:rPr>{''.join(props)}</w:rPr>{inner}</w:r>"
            if look.link:
                rid = self._links.setdefault(look.link, f"rLink{len(self._links) + 1}")
                run = f'<w:hyperlink r:id="{rid}">{run}</w:hyperlink>'
            out.append(run)
        return "".join(out)

    # ------------------------------------------------------------ on every page
    def repeated(self, lines: list[Line]) -> None:
        """Headers and footers become Word's own."""
        same: dict[tuple, list[Line]] = {}
        for x in lines:
            top = x.rect[1] < 0.5 * self._source.heights[x.page]
            key = top, round(x.rect[1] / 6), re.sub(r"[0-9]+", "#", " ".join(x.text.split()))
            same.setdefault(key, []).append(x)
        for (top, _, _), group in sorted(same.items(), key=lambda g: g[0][:2]):
            first = group[0]
            text = _clean(first.text.strip())
            xml = escape(text)
            if len({x.text for x in group}) > 1:  # with the number of the page
                xml = self._numbered(xml, first.page + 1)
            xml = f'<w:r><w:t xml:space="preserve">{xml}</w:t></w:r>'
            align = _tag("jc", self._side(first))
            self._fixed["header" if top else "footer"] += (
                f'<w:p><w:pPr><w:spacing w:after="0"/>{align}</w:pPr>{xml}</w:p>'
            )

    def _numbered(self, xml: str, page: int) -> str:
        wanted = [(str(page), "PAGE"), (str(len(self._source.pages)), "NUMPAGES")]

        def field(m: re.Match) -> str:
            if not wanted or m.group() != wanted[0][0]:
                return m.group()
            number, what = wanted.pop(0)
            return (
                f'</w:t></w:r><w:fldSimple w:instr=" {what} "><w:r><w:t>{number}</w:t></w:r>'
                f'</w:fldSimple><w:r><w:t xml:space="preserve">'
            )

        return re.sub(r"(?<![&#])[0-9]+", field, xml)

    def _side(self, line: Line) -> str:
        x0, _, x1, _ = line.rect
        left, right = x0, self._page.width - x1
        if abs(left - right) < 0.06 * self._page.width:
            return "center"
        return "right" if right < left else "left"

    # ------------------------------------------------------------ tables
    def _table(self, p: Piece) -> str:
        rows = p.rows or []
        count = max(map(len, rows))
        widths = self._column_widths(rows, count)
        right = rebuild.number_columns(rows)
        edge = "".join(
            f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="888888"/>'
            for side in ("top", "left", "bottom", "right", "insideH", "insideV")
        )
        borders = f"<w:tblBorders>{edge}</w:tblBorders>" if p.ruled else ""
        out = [
            f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/>{borders}'
            f'<w:tblLayout w:type="fixed"/><w:tblCellMar>'
            '<w:top w:w="30" w:type="dxa"/><w:left w:w="90" w:type="dxa"/>'
            '<w:bottom w:w="30" w:type="dxa"/><w:right w:w="90" w:type="dxa"/>'
            "</w:tblCellMar></w:tblPr><w:tblGrid>",
            *(f'<w:gridCol w:w="{w}"/>' for w in widths),
            "</w:tblGrid>",
        ]
        for n, row in enumerate(rows):
            head = p.head and n == 0
            out.append("<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if head else ""))
            for c in range(count):
                text = _clean(row[c]) if c < len(row) else ""
                align = _tag("jc", "right") if c in right else ""
                out.append(
                    f'<w:tc><w:tcPr><w:tcW w:w="{widths[c]}" w:type="dxa"/></w:tcPr>'
                    f'<w:p><w:pPr><w:spacing w:after="0"/>{align}</w:pPr><w:r>'
                    f"<w:rPr>{'<w:b/>' if head else ''}</w:rPr>"
                    f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p></w:tc>'
                )
            out.append("</w:tr>")
        out.append("</w:tbl><w:p/>")  # tables in a row would grow together
        return "".join(out)

    def _column_widths(self, rows: list[list[str]], count: int) -> list[int]:
        """In twentieths of a point, after what stands in the columns."""
        need = [
            max(4, min(40, max((len(r[c]) for r in rows if c < len(r)), default=0)))
            for c in range(count)
        ]
        return [round(20 * self._width * n / sum(need)) for n in need]

    # ------------------------------------------------------------ pictures
    def _picture(self, p: Piece) -> str:
        data = self._source.archive.read_entry(p.picture)
        pix = pymupdf.Pixmap(data)
        w = min(p.width, self._width)
        h = w * pix.height / max(1, pix.width)
        most = 0.85 * (self._page.height - 2 * self._edge)
        if h > most:
            w, h = w * most / h, most
        rid = self._pictures.setdefault(p.picture, f"rPic{len(self._pictures) + 1}")
        self._shapes += 1
        n, size = self._shapes, f'cx="{round(w * EMU)}" cy="{round(h * EMU)}"'
        return (
            f"<w:r><w:drawing><wp:inline><wp:extent {size}/>"
            f'<wp:docPr id="{n}" name="Bild {n}"/>'
            f'<a:graphic><a:graphicData uri="{_PIC}"><pic:pic><pic:nvPicPr>'
            f'<pic:cNvPr id="{n}" name="Bild {n}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch>'
            f'</pic:blipFill><pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {size}/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            f"</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
        )

    # ------------------------------------------------------------ the file
    def save(self, out: Path, xml: str, doc: pymupdf.Document) -> None:
        w, h, edge = (round(20 * v) for v in (self._page.width, self._page.height, self._edge))
        wide = ' w:orient="landscape"' if w > h else ""
        names = {"r": _R, "a": _A, "pic": _PIC, "wp": _WP, "w": _W}
        spaces = " ".join(f'xmlns:{k}="{v}"' for k, v in names.items())
        fixed = {k: v for k, v in self._fixed.items() if v}
        shown = "".join(f'<w:{k}Reference w:type="default" r:id="r{k}"/>' for k in fixed)
        files = {
            "word/document.xml": (
                f"<w:document {spaces}><w:body>{xml}<w:sectPr>{shown}"
                f'<w:pgSz w:w="{w}" w:h="{h}"{wide}/><w:pgMar w:top="{edge}" w:right="{edge}" '
                f'w:bottom="{edge}" w:left="{edge}" w:header="400" w:footer="400" w:gutter="0"/>'
                f"</w:sectPr></w:body></w:document>"
            ),
            "word/styles.xml": self._styles(doc),
            "word/numbering.xml": _NUMBERING,
        }
        base = f"{_R}/"
        links = [
            f'<Relationship Id="rStyles" Type="{base}styles" Target="styles.xml"/>',
            f'<Relationship Id="rNumbers" Type="{base}numbering" Target="numbering.xml"/>',
        ]
        for k, content in fixed.items():
            links.append(f'<Relationship Id="r{k}" Type="{base}{k}" Target="{k}1.xml"/>')
            kind = "hdr" if k == "header" else "ftr"
            files[f"word/{k}1.xml"] = f"<w:{kind} {spaces}>{content}</w:{kind}>"
        media: dict[str, bytes] = {}
        for name, rid in self._pictures.items():
            links.append(f'<Relationship Id="{rid}" Type="{base}image" Target="media/{name}"/>')
            media[f"word/media/{name}"] = self._source.archive.read_entry(name)
        for link, rid in self._links.items():
            links.append(f'<Relationship Id="{rid}" Type="{base}hyperlink" '
                         f'Target={quoteattr(link)} TargetMode="External"/>')  # fmt: skip
        rels = f"{_PKG}/relationships"
        files["word/_rels/document.xml.rels"] = (
            f'<Relationships xmlns="{rels}">{"".join(links)}</Relationships>'
        )
        files["_rels/.rels"] = (
            f'<Relationships xmlns="{rels}"><Relationship Id="r1" Type="{base}officeDocument" '
            f'Target="word/document.xml"/><Relationship Id="r2" '
            f'Type="{rels}/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'
        )
        meta = doc.metadata or {}
        files["docProps/core.xml"] = (
            f'<cp:coreProperties xmlns:cp="{_PKG}/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{escape(_clean(meta.get('title') or ''))}</dc:title>"
            f"<dc:creator>{escape(_clean(meta.get('author') or ''))}</dc:creator>"
            "</cp:coreProperties>"
        )
        files["[Content_Types].xml"] = _types(fixed)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name in ("[Content_Types].xml", *(n for n in files if n[0] != "[")):
                z.writestr(name, _HEAD + files[name])
            for name, data in media.items():
                z.writestr(name, data, zipfile.ZIP_STORED)

    def _styles(self, doc: pymupdf.Document) -> str:
        font = "Times New Roman" if self._source.serif > self._source.sans else "Arial"
        size = round(2 * self._body)
        kind, lang = doc.xref_get_key(doc.pdf_catalog(), "Lang")
        lang = lang if kind == "string" and re.fullmatch(r"[A-Za-z]{2}(-\w{2})?", lang) else "de-CH"
        fonts = f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>'
        normal = _tag("basedOn", "Normal")
        heads = "".join(
            f'<w:style w:type="paragraph" w:styleId="Heading{n}">{_tag("name", f"heading {n}")}'
            f"{normal}{_tag('next', 'Normal')}<w:qFormat/><w:pPr><w:keepNext/>"
            f'<w:spacing w:before="{360 - 60 * n}" w:after="120" w:line="240" w:lineRule="auto"/>'
            f"{_tag('outlineLvl', n - 1)}</w:pPr><w:rPr><w:b/>"
            f"{_tag('sz', size + 12 - 3 * n)}</w:rPr></w:style>"
            for n in (1, 2, 3)
        )
        return (
            f'<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr>{fonts}'
            f'{_tag("sz", size)}{_tag("szCs", size)}<w:lang w:val="{lang}"/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="264" w:lineRule="auto"/></w:pPr>'
            '</w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" '
            f'w:styleId="Normal">{_tag("name", "Normal")}<w:qFormat/></w:style>{heads}'
            f'<w:style w:type="paragraph" w:styleId="ListParagraph">{_tag("name", "List Paragraph")}'
            f'{normal}<w:pPr><w:spacing w:after="60"/><w:ind w:left="360"/></w:pPr></w:style>'
            f'<w:style w:type="character" w:styleId="Hyperlink">{_tag("name", "Hyperlink")}'
            f"<w:rPr>{_tag('color', '0563C1')}{_tag('u', 'single')}</w:rPr></w:style></w:styles>"
        )


def _without(runs: list[Run], count: int) -> list[Run]:
    out = []
    for r in runs:
        cut = min(count, len(r.text))
        count -= cut
        if r.text[cut:]:
            out.append(r._replace(text=r.text[cut:]))
    return out


_NUMBERING = (
    f'<w:numbering xmlns:w="{_W}"><w:abstractNum w:abstractNumId="0">'
    f'<w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0">{_tag("start", 1)}'
    f"{_tag('numFmt', 'bullet')}{_tag('lvlText', '•')}{_tag('lvlJc', 'left')}"
    '<w:pPr><w:ind w:left="360" w:hanging="260"/></w:pPr></w:lvl></w:abstractNum>'
    f'<w:num w:numId="1">{_tag("abstractNumId", 0)}</w:num></w:numbering>'
)
_TYPES = (
    f'<Types xmlns="{_PKG}/content-types">'
    f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Default Extension="png" ContentType="image/png"/>'
    '<Default Extension="jpeg" ContentType="image/jpeg"/>'
    f'<Override PartName="/word/document.xml" ContentType="{_DOC}.document.main+xml"/>'
    f'<Override PartName="/word/styles.xml" ContentType="{_DOC}.styles+xml"/>'
    f'<Override PartName="/word/numbering.xml" ContentType="{_DOC}.numbering+xml"/>'
    '<Override PartName="/docProps/core.xml" '
    'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
)


def _types(fixed) -> str:
    parts = "".join(
        f'<Override PartName="/word/{k}1.xml" ContentType="{_DOC}.{k}+xml"/>' for k in fixed
    )
    return f"{_TYPES}{parts}</Types>"


def words(path: Path) -> Counter[str]:
    """What a file holds, to check it."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    from xml.etree import ElementTree

    root = ElementTree.fromstring(xml)
    return rebuild._letters("".join(t.text or "" for t in root.iter(f"{{{_W}}}t")))
