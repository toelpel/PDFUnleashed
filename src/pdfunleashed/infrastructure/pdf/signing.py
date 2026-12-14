"""Signing a PDF with a certificate, as an incremental update (ADR-0011).

The signature is a CMS SignedData after PAdES baseline B-B (ETSI EN 319 142-1): detached, SHA-256,
with the signer's certificate and its hash (signing-certificate-v2) in the signed attributes, the
time in the signature dictionary. The bytes before the update stay exactly as they were, so earlier
signatures stay valid. MuPDF writes the new objects; their placeholders are then filled in.
"""

from __future__ import annotations

import datetime
import hashlib
from pathlib import Path

import pymupdf
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from .errors import PdfError

_RANGE_PLACEHOLDER = "[0 9999999999 9999999999 9999999999]"
MIN_FONT, MAX_FONT = 5.0, 12.0
INK = (0.12, 0.23, 0.54)  # the dark blue of a pen

Key = rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey


# ------------------------------------------------------------------ writing DER
def _der(tag: int, body: bytes) -> bytes:
    size = len(body)
    if size < 0x80:
        return bytes([tag, size]) + body
    count = (size.bit_length() + 7) // 8
    return bytes([tag, 0x80 | count]) + size.to_bytes(count, "big") + body


def _seq(*parts: bytes) -> bytes:
    return _der(0x30, b"".join(parts))


def _set(*parts: bytes) -> bytes:
    return _der(0x31, b"".join(sorted(parts)))  # DER: a SET OF in the order of its encodings


def _oid(text: str) -> bytes:
    first, second, *rest = (int(x) for x in text.split("."))
    body = bytearray([first * 40 + second])
    for n in rest:
        chunk = [n & 0x7F]
        n >>= 7
        while n:
            chunk.append(0x80 | (n & 0x7F))
            n >>= 7
        body.extend(reversed(chunk))
    return _der(0x06, bytes(body))


def _int(n: int) -> bytes:
    return _der(0x02, n.to_bytes(n.bit_length() // 8 + 1, "big"))


_DATA = "1.2.840.113549.1.7.1"
_SHA256 = _seq(_oid("2.16.840.1.101.3.4.2.1"))


def cms(digest: bytes, key: Key, certs: list[x509.Certificate]) -> bytes:
    """A detached CMS signature over a SHA-256 ``digest``; ``certs[0]`` is the signer."""
    signer_der = certs[0].public_bytes(serialization.Encoding.DER)
    attributes = _set(
        _seq(_oid("1.2.840.113549.1.9.3"), _set(_oid(_DATA))),  # content type
        _seq(_oid("1.2.840.113549.1.9.4"), _set(_der(0x04, digest))),  # message digest
        _seq(  # signing-certificate-v2: the hash of the signer's certificate, SHA-256 by default
            _oid("1.2.840.113549.1.9.16.2.47"),
            _set(_seq(_seq(_seq(_der(0x04, hashlib.sha256(signer_der).digest()))))),
        ),
    )
    if isinstance(key, rsa.RSAPrivateKey):
        value = key.sign(attributes, padding.PKCS1v15(), hashes.SHA256())
        algorithm = _seq(_oid("1.2.840.113549.1.1.11"), b"\x05\x00")
    else:
        value = key.sign(attributes, ec.ECDSA(hashes.SHA256()))
        algorithm = _seq(_oid("1.2.840.10045.4.3.2"))
    signer = _seq(
        _int(1),
        _seq(certs[0].issuer.public_bytes(), _int(certs[0].serial_number)),
        _SHA256,
        b"\xa0" + attributes[1:],  # the same attributes, tagged [0] IMPLICIT
        algorithm,
        _der(0x04, value),
    )
    every = b"".join(c.public_bytes(serialization.Encoding.DER) for c in certs)
    signed_data = _seq(_int(1), _set(_SHA256), _seq(_oid(_DATA)), _der(0xA0, every), _set(signer))
    return _seq(_oid("1.2.840.113549.1.7.2"), _der(0xA0, signed_data))


# ------------------------------------------------------------------ the PDF
def _pdf_text(text: str) -> str:
    raw = text.encode("cp1252", "replace")
    out = []
    for b in raw:
        c = chr(b)
        out.append("\\" + c if c in "\\()" else c if 32 <= b < 127 else f"\\{b:03o}")
    return "(" + "".join(out) + ")"


def _pdf_date(when: datetime.datetime) -> str:
    offset = when.utcoffset() or datetime.timedelta()
    sign = "-" if offset < datetime.timedelta() else "+"
    minutes = abs(int(offset.total_seconds())) // 60
    return f"(D:{when:%Y%m%d%H%M%S}{sign}{minutes // 60:02d}'{minutes % 60:02d}')"


def _fit(lines: list[str], width: float, height: float) -> float:
    size = min(MAX_FONT, height / (len(lines) * 1.25 + 0.4))
    for n, line in enumerate(lines):
        font = "hebo" if n == 0 else "helv"
        wide = pymupdf.get_text_length(line, font, 1)
        if wide:
            size = min(size, (width - 8) / wide)
    return max(MIN_FONT, size)


def _appearance(lines: list[str], width: float, height: float) -> bytes:
    """The visible stamp: a thin line to the left, the lines of text beside it."""
    size = _fit(lines, width, height)
    lead = size * 1.25
    top = (height + len(lines) * lead) / 2 - size
    ops = [f"q {INK[0]} {INK[1]} {INK[2]} RG 0.8 w 2 2 m 2 {height - 2:.2f} l S Q",
           f"q {INK[0]} {INK[1]} {INK[2]} rg BT"]  # fmt: skip
    for n, line in enumerate(lines):
        font = "/FB" if n == 0 else "/FR"
        ops.append(f"{font} {size:.2f} Tf 1 0 0 1 7 {top - n * lead:.2f} Tm {_pdf_text(line)} Tj")
    ops.append("ET Q")
    return "\n".join(ops).encode("latin-1")


def _append(doc: pymupdf.Document, xref: int, key: str, ref: str) -> None:
    """Add ``ref`` to the array at ``key``, wherever the array is kept."""
    kind, value = doc.xref_get_key(xref, key)
    if kind == "xref":
        target = int(value.split()[0])
        inner = doc.xref_object(target, compressed=True).strip()
        doc.update_object(target, inner[:-1] + f" {ref}]" if inner.endswith("]") else f"[{ref}]")
    elif kind == "array":
        doc.xref_set_key(xref, key, value[:-1] + f" {ref}]")
    else:
        doc.xref_set_key(xref, key, f"[{ref}]")


def _field_name(doc: pymupdf.Document) -> str:
    taken = set()
    for page in doc:
        for widget in page.widgets() or ():
            taken.add(widget.field_name)
    n = 1
    while f"Signatur{n}" in taken:
        n += 1
    return f"Signatur{n}"


def refuse(doc: pymupdf.Document) -> None:
    """Raise if this document must not get another signature."""
    catalog = doc.pdf_catalog()
    if doc.xref_get_key(catalog, "AcroForm/XFA")[0] != "null":
        raise PdfError("sign_xfa", "PDFs mit XFA-Formular können nicht unterschrieben werden.")
    kind, value = doc.xref_get_key(catalog, "Perms/DocMDP")
    if kind == "xref":
        sig = int(value.split()[0])
        for key in ("Reference/0/TransformParams/P", "Reference/TransformParams/P"):
            p = doc.xref_get_key(sig, key)
            if p[0] == "int" and p[1] == "1":
                raise PdfError(
                    "sign_locked",
                    "Dieses PDF wurde so zertifiziert, dass keine weitere Unterschrift erlaubt ist.",
                )


def sign(path: Path, key: Key, certs: list[x509.Certificate], options: dict) -> str:
    """Sign the PDF at ``path`` in place, by appending to it. Gives the new field's name.

    ``options``: ``page`` and ``rect`` (points on the page as it is seen) for a visible stamp, or
    no rect for an invisible signature; ``lines`` of the stamp; ``reason``, ``place``; ``when``.
    """
    original = path.read_bytes()
    when = datetime.datetime.fromisoformat(options["when"])
    every = sum(len(c.public_bytes(serialization.Encoding.DER)) for c in certs)
    space = (every + 4096 + 1023) // 1024 * 1024  # bytes for the signature, with room to spare
    with pymupdf.open(path) as doc:
        refuse(doc)
        if not doc.can_save_incrementally():
            raise PdfError("sign_rewrite", "Dieses PDF muss zuerst neu gespeichert werden.")
        name = _field_name(doc)
        page = doc[options.get("page") or 0]
        sig = doc.get_new_xref()
        doc.update_object(sig, "<<>>")
        values = {
            "Type": "/Sig", "Filter": "/Adobe.PPKLite", "SubFilter": "/ETSI.CAdES.detached",
            "ByteRange": _RANGE_PLACEHOLDER, "Contents": "<" + "00" * space + ">",
            "M": _pdf_date(when), "Name": _pdf_text(options.get("signer", "")),
        }  # fmt: skip
        if options.get("reason"):
            values["Reason"] = _pdf_text(options["reason"])
        if options.get("place"):
            values["Location"] = _pdf_text(options["place"])
        for k, v in values.items():
            doc.xref_set_key(sig, k, v)
        widget = doc.get_new_xref()
        if options.get("rect"):
            seen = pymupdf.Rect(options["rect"]) & page.rect
            if seen.is_empty:
                raise PdfError("sign_place", "Der Vermerk liegt nicht auf der Seite.")
            inner = seen * page.derotation_matrix
            box = inner * ~page.transformation_matrix
            box.normalize()
            stream = doc.get_new_xref()
            fonts = ("<</FB<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold"
                     "/Encoding/WinAnsiEncoding>>/FR<</Type/Font/Subtype/Type1"
                     "/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>>>")  # fmt: skip
            turn = {0: "1 0 0 1 0 0", 90: "0 1 -1 0 0 0", 180: "-1 0 0 -1 0 0",
                    270: "0 -1 1 0 0 0"}[page.rotation]  # fmt: skip
            doc.update_object(
                stream,
                f"<</Type/XObject/Subtype/Form/BBox[0 0 {seen.width:.2f} {seen.height:.2f}]"
                f"/Matrix[{turn}]/Resources<</Font{fonts}>>>>",
            )
            doc.update_stream(stream, _appearance(options["lines"], seen.width, seen.height))
            rect = f"[{box.x0:.2f} {box.y0:.2f} {box.x1:.2f} {box.y1:.2f}]"
            look = f"/AP<</N {stream} 0 R>>"
        else:
            rect, look = "[0 0 0 0]", ""
        doc.update_object(
            widget,
            f"<</Type/Annot/Subtype/Widget/FT/Sig/T{_pdf_text(name)}/F 132/V {sig} 0 R"
            f"/P {page.xref} 0 R/Rect{rect}{look}>>",
        )
        _append(doc, page.xref, "Annots", f"{widget} 0 R")
        catalog = doc.pdf_catalog()
        if doc.xref_get_key(catalog, "AcroForm")[0] == "null":
            doc.xref_set_key(catalog, "AcroForm", "<<>>")
        form_kind, form_value = doc.xref_get_key(catalog, "AcroForm")
        form, prefix = (
            (int(form_value.split()[0]), "") if form_kind == "xref" else (catalog, "AcroForm/")
        )
        _append(doc, form, f"{prefix}Fields", f"{widget} 0 R")
        doc.xref_set_key(form, f"{prefix}SigFlags", "3")
        doc.save(path, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    _fill(path, original, space, key, certs)
    return name


def _fill(path: Path, original: bytes, space: int, key: Key, certs: list) -> None:
    """Put the byte range and the signature into the placeholders MuPDF wrote."""
    data = bytearray(path.read_bytes())
    problem = PdfError("sign_failed", "Die Unterschrift konnte nicht geschrieben werden.")
    if not data.startswith(original):
        raise problem
    hole = b"<" + b"0" * (2 * space) + b">"
    at = data.find(hole, len(original))
    ranged = data.find(b"/ByteRange" + _RANGE_PLACEHOLDER.encode(), len(original))
    if at < 0 or ranged < 0 or data.find(hole, at + 1) >= 0:
        raise problem
    after = at + len(hole)
    start = ranged + len(b"/ByteRange")
    text = f"[0 {at} {after} {len(data) - after}]".encode()
    width = len(_RANGE_PLACEHOLDER)
    data[start : start + width] = text[:-1] + b" " * (width - len(text)) + b"]"
    digest = hashlib.sha256(bytes(data[:at]) + bytes(data[after:])).digest()
    blob = cms(digest, key, certs).hex().encode()
    if len(blob) > 2 * space:
        raise problem
    data[at + 1 : at + 1 + len(blob)] = blob
    path.write_bytes(bytes(data))
