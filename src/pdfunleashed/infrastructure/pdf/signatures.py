"""Checking the digital signatures of a PDF, offline (ADR-0010).

What is checked: that the signed bytes are unchanged (digest), that the signature belongs to the
certificate in it, whether the file was changed after signing, and whether the certificate was
valid when it signed. What is not checked: whether the issuer of the certificate is trusted, and
whether it was revoked. Both need lists from the internet; the answer says so instead of guessing.
"""

from __future__ import annotations

import datetime
import hashlib
from collections.abc import Iterator
from pathlib import Path

import pymupdf
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from cryptography.x509.oid import NameOID

mupdf = pymupdf.mupdf

_HASHES = {
    "1.3.14.3.2.26": ("sha1", hashes.SHA1), "2.16.840.1.101.3.4.2.1": ("sha256", hashes.SHA256),
    "2.16.840.1.101.3.4.2.2": ("sha384", hashes.SHA384),
    "2.16.840.1.101.3.4.2.3": ("sha512", hashes.SHA512),
}  # fmt: skip
_PSS = "1.2.840.113549.1.1.10"
_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
_SIGNING_TIME = "1.2.840.113549.1.9.5"
_TIME_STAMP = "1.2.840.113549.1.9.16.2.14"
_SUPPORTED = {"adbe.pkcs7.detached", "ETSI.CAdES.detached", "adbe.pkcs7.sha1"}


class _Bad(Exception):
    """The signature data cannot be read."""


# ------------------------------------------------------------------ reading DER
def _item(data: bytes, at: int) -> tuple[int, int, int, int]:
    """Tag, where its content starts, where it ends, where the item starts."""
    if at + 2 > len(data):
        raise _Bad
    tag, size, head = data[at], data[at + 1], at + 2
    if size & 0x80:
        count = size & 0x7F
        if not 0 < count <= 4 or head + count > len(data):
            raise _Bad
        size = int.from_bytes(data[head : head + count], "big")
        head += count
    if head + size > len(data):
        raise _Bad
    return tag, head, head + size, at


def _children(data: bytes, start: int, end: int) -> Iterator[tuple[int, int, int, int]]:
    at = start
    while at < end:
        tag, head, stop, first = _item(data, at)
        yield tag, head, stop, first
        at = stop


def _oid(raw: bytes) -> str:
    if not raw:
        raise _Bad
    parts, value = [raw[0] // 40, raw[0] % 40], 0
    for b in raw[1:]:
        value = (value << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(value)
            value = 0
    return ".".join(map(str, parts))


def _first_oid(data: bytes, start: int, end: int) -> str:
    tag, head, stop, _ = next(_children(data, start, end))
    if tag != 0x06:
        raise _Bad
    return _oid(data[head:stop])


def _time(raw: bytes, tag: int) -> datetime.datetime:
    text = raw.decode("ascii").rstrip("Z")
    if tag == 0x17:  # UTCTime: two-digit year
        year = int(text[:2])
        text = f"{1900 + year if year >= 50 else 2000 + year}{text[2:]}"
    return datetime.datetime.strptime(text[:14], "%Y%m%d%H%M%S").replace(tzinfo=datetime.UTC)


# ------------------------------------------------------------------ one signature
def _signed_data(der: bytes) -> tuple[list[tuple], list[x509.Certificate], tuple, bytes | None]:
    """The parts of a CMS SignedData: its children, the certificates, the first signer."""
    tag, head, stop, _ = _item(der, 0)
    if tag != 0x30:
        raise _Bad
    parts = list(_children(der, head, stop))
    if len(parts) < 2 or parts[1][0] != 0xA0:
        raise _Bad
    tag, head, stop, _ = _item(der, parts[1][1])
    signed = list(_children(der, head, stop))
    certs, content = [], None
    for tag, h, s, _ in signed:
        if tag == 0xA0:
            for t, _h, cs, first in _children(der, h, s):
                if t == 0x30:
                    with _ignored():
                        certs.append(x509.load_der_x509_certificate(der[first:cs]))
    encap = signed[2]
    for tag, h, _s, _ in _children(der, encap[1], encap[2]):
        if tag == 0xA0:
            inner = _item(der, h)
            content = der[inner[1] : inner[2]]
    signers = list(_children(der, signed[-1][1], signed[-1][2]))
    if signed[-1][0] != 0x31 or not signers:
        raise _Bad
    return signed, certs, signers[0], content


class _ignored:
    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        return kind is not None and issubclass(kind, ValueError)


def _check(der: bytes, covered: bytes, sub_filter: str) -> dict:
    _signed, certs, signer, content = _signed_data(der)
    parts = list(_children(der, signer[1], signer[2]))
    sid, digest_alg = parts[1], parts[2]
    digest_name, digest_cls = _HASHES.get(_first_oid(der, digest_alg[1], digest_alg[2]),
                                          (None, None))  # fmt: skip
    if digest_name is None:
        return {"problem": "unknown_hash"}
    at = 3
    attrs = None
    if parts[at][0] == 0xA0:
        attrs = parts[at]
        at += 1
    sig_alg, signature = parts[at], parts[at + 1]
    sig_oid = _first_oid(der, sig_alg[1], sig_alg[2])
    unsigned = parts[at + 2] if len(parts) > at + 2 and parts[at + 2][0] == 0xA1 else None

    data = covered
    if sub_filter == "adbe.pkcs7.sha1":
        if content is None or hashlib.sha1(covered).digest() != content:
            return {"problem": "digest", "certs": certs}
        data = content
    found_digest, when = None, None
    if attrs:
        for _t, h, s, _ in _children(der, attrs[1], attrs[2]):
            kids = list(_children(der, h, s))
            oid = _oid(der[kids[0][1] : kids[0][2]])
            values = list(_children(der, kids[1][1], kids[1][2]))
            if oid == _MESSAGE_DIGEST and values:
                found_digest = der[values[0][1] : values[0][2]]
            elif oid == _SIGNING_TIME and values:
                with _ignored():
                    when = _time(der[values[0][1] : values[0][2]], values[0][0])
        intact = found_digest == hashlib.new(digest_name, data).digest()
        signed_bytes = b"\x31" + der[attrs[3] + 1 : attrs[2]]
    else:
        intact = True  # the signature itself covers the data
        signed_bytes = data
    stamped = False
    if unsigned:
        for _t, h, s, _ in _children(der, unsigned[1], unsigned[2]):
            stamped |= _first_oid(der, h, s) == _TIME_STAMP

    cert = _signer_certificate(der, sid, certs)
    out = {"certs": certs, "cert": cert, "when": when, "stamped": stamped}
    if not intact:
        return out | {"problem": "digest"}
    if cert is None:
        return out | {"problem": "no_certificate"}
    raw_signature = der[signature[1] : signature[2]]
    try:
        _verify(cert.public_key(), raw_signature, signed_bytes, digest_cls(), sig_oid)
    except InvalidSignature:
        return out | {"problem": "signature"}
    except UnsupportedAlgorithm, ValueError, TypeError:
        return out | {"problem": "unknown_hash"}
    return out | {"problem": ""}


def _signer_certificate(der: bytes, sid: tuple, certs: list) -> x509.Certificate | None:
    if sid[0] == 0x30:  # issuer and serial number
        kids = list(_children(der, sid[1], sid[2]))
        issuer = der[kids[0][3] : kids[0][2]]
        serial = int.from_bytes(der[kids[1][1] : kids[1][2]], "big", signed=True)
        for c in certs:
            if c.serial_number == serial and c.issuer.public_bytes() == issuer:
                return c
    elif sid[0] == 0x80:  # subject key identifier
        wanted = der[sid[1] : sid[2]]
        for c in certs:
            with _ignored():
                ext = c.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
                if ext.value.digest == wanted:
                    return c
    return None


def _verify(key, signature: bytes, data: bytes, digest, sig_oid: str) -> None:
    if isinstance(key, rsa.RSAPublicKey):
        pad = (padding.PSS(mgf=padding.MGF1(digest), salt_length=padding.PSS.AUTO)
               if sig_oid == _PSS else padding.PKCS1v15())  # fmt: skip
        key.verify(signature, data, pad, digest)
    elif isinstance(key, ec.EllipticCurvePublicKey):
        key.verify(signature, data, ec.ECDSA(digest))
    elif isinstance(key, ed25519.Ed25519PublicKey):
        key.verify(signature, data)
    else:
        raise UnsupportedAlgorithm("key")


# ------------------------------------------------------------------ the document
def _name(n: x509.Name, oid) -> str:
    found = n.get_attributes_for_oid(oid)
    return str(found[0].value) if found else ""


def _pdf_time(text: str) -> datetime.datetime | None:
    text = text.removeprefix("D:")
    try:
        when = datetime.datetime.strptime(text[:14], "%Y%m%d%H%M%S")
    except ValueError:
        return None
    rest = text[14:].replace("'", "")
    if rest[:1] in "+-" and len(rest) >= 5:
        sign = 1 if rest[0] == "+" else -1
        offset = datetime.timedelta(hours=int(rest[1:3]), minutes=int(rest[3:5]))
        return when.replace(tzinfo=datetime.timezone(sign * offset))
    return when.replace(tzinfo=datetime.UTC)


def _key(doc: pymupdf.Document, xref: int, key: str) -> str:
    kind, value = doc.xref_get_key(xref, key)
    return value if kind not in ("null", "") else ""


def _string(doc: pymupdf.Document, xref: int, key: str) -> str:
    value = _key(doc, xref, key)
    return value.strip("()") if value else ""


MAX_COMPARED = 200_000  # objects; beyond that any later revision counts as a change
_PAGE_EXTRA = {"Annots"}
_CATALOG_EXTRA = {"AcroForm", "DSS", "Perms"}


def _keys(doc: pymupdf.Document, xref: int) -> dict[str, tuple[str, str]]:
    return {k: doc.xref_get_key(xref, k) for k in doc.xref_get_keys(xref)}


def _changed_since(doc: pymupdf.Document, data: bytes, end: int) -> bool:
    """Whether what was added after the signed revision changes more than it may.

    Additions that leave the signed content as it was: more signatures, filled-in form fields,
    comments, and the data for checking signatures later (DSS). Anything else counts as a change.
    """
    try:
        signed = pymupdf.open(stream=data[:end], filetype="pdf")
    except RuntimeError, ValueError:
        return True
    with signed:
        if signed.is_repaired or max(doc.xref_length(), signed.xref_length()) > MAX_COMPARED:
            return True
        annots, appearances = set(), set()
        for page in doc:
            for xref, _kind, _id in page.annot_xrefs():
                annots.add(xref)
                for state in ("N", "D", "R"):
                    kind, value = doc.xref_get_key(xref, f"AP/{state}")
                    if kind == "xref":
                        appearances.add(int(value.split()[0]))
                    elif kind == "dict":
                        appearances.update(int(v) for v in value.split()[1::3] if v.isdigit())
        catalog = signed.pdf_catalog()
        pages = {signed.page_xref(n) for n in range(signed.page_count)}
        form = doc.xref_get_key(catalog, "AcroForm")
        form_xref = int(form[1].split()[0]) if form[0] == "xref" else 0
        for xref in range(1, signed.xref_length()):
            if xref >= doc.xref_length():
                return True
            before = signed.xref_object(xref, compressed=True)
            after = doc.xref_object(xref, compressed=True)
            if before == after and (
                not signed.xref_is_stream(xref)
                or signed.xref_stream_raw(xref) == doc.xref_stream_raw(xref)
            ):
                continue
            if xref in annots or xref in appearances or xref == form_xref:
                continue
            if xref not in pages and (
                doc.xref_get_key(xref, "FT")[0] != "null"
                or doc.xref_get_key(xref, "T")[0] != "null"
            ):
                continue  # a form field: filled in or signed
            allowed = _PAGE_EXTRA if xref in pages else _CATALOG_EXTRA if xref == catalog else None
            if allowed is None:
                return True
            old, new = _keys(signed, xref), _keys(doc, xref)
            if any(old.get(k) != new.get(k) for k in set(old) | set(new) if k not in allowed):
                return True
    return False


def check(doc: pymupdf.Document, path: Path) -> list[dict]:
    """Every signed signature field, in page order."""
    data = path.read_bytes()
    pages = {}
    for page in doc:
        for xref, _kind, _id in page.annot_xrefs():
            pages.setdefault(xref, page.number)
    out = [_one(doc, data, xref, name, pages.get(xref, -1)) for xref, name in _fields(doc)]
    found = [s for s in out if s]
    found.sort(key=lambda s: s["page"])
    return found


def _fields(doc: pymupdf.Document) -> list[tuple[int, str]]:
    """Signature fields of the form, with their full names; not only those on pages."""
    kind, value = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/Fields")
    todo = [(int(x), "") for x in value.strip("[]").split()[0::3]] if kind == "array" else []
    seen, out = set(), []
    while todo and len(seen) < 10_000:
        xref, parent = todo.pop(0)
        if xref in seen or not 0 < xref < doc.xref_length():
            continue
        seen.add(xref)
        part = _string(doc, xref, "T")
        name = f"{parent}.{part}" if parent and part else parent or part
        if _key(doc, xref, "FT") == "/Sig" and _key(doc, xref, "V"):
            out.append((xref, name))  # its widgets, if apart, are kids without a value
            continue
        kind, kids = doc.xref_get_key(xref, "Kids")
        if kind == "array":
            todo.extend((int(x), name) for x in kids.strip("[]").split()[0::3])
    return out


def _one(doc: pymupdf.Document, data: bytes, xref: int, name: str, page: int) -> dict | None:
    ranges = _key(doc, xref, "V/ByteRange")
    if not ranges:
        return None  # an empty field, waiting for a signature
    sub_filter = _key(doc, xref, "V/SubFilter").lstrip("/")
    item = {
        "field": name, "page": page, "signer": "", "organisation": "",
        "issuer": "", "when": "", "stamped": False, "intact": False, "whole": False,
        "changed": False, "cert_valid": None, "self_signed": False, "problem": "",
        "reason": _string(doc, xref, "V/Reason"), "place": _string(doc, xref, "V/Location"),
    }  # fmt: skip
    try:
        a, b, c, d = (int(v) for v in ranges.strip("[]").split())
    except ValueError:
        return item | {"problem": "unreadable"}
    if a != 0 or b < 0 or c < b or c + d > len(data):
        return item | {"problem": "unreadable"}
    hexed = data[b:c].strip(b"<>").translate(None, b" \r\n\t")
    try:
        der = bytes.fromhex(hexed.decode("ascii"))
        der = der[: _item(der, 0)[2]]  # without the zeros the space was filled with
    except ValueError, UnicodeDecodeError, _Bad:
        return item | {"problem": "unreadable"}
    if sub_filter not in _SUPPORTED:
        return item | {"problem": "unknown_kind"}
    try:
        found = _check(der, data[a : a + b] + data[c : c + d], sub_filter)
    except _Bad, StopIteration, IndexError:
        return item | {"problem": "unreadable"}
    cert = found.get("cert")
    when = found.get("when") or _pdf_time(_string(doc, xref, "V/M"))
    item |= {
        "intact": found["problem"] == "", "problem": found["problem"],
        "whole": c + d == len(data), "stamped": found.get("stamped", False),
        "when": when.isoformat() if when else "",
    }  # fmt: skip
    item["changed"] = not item["whole"] and _changed_since(doc, data, c + d)
    if cert is not None:
        item |= {
            "signer": _name(cert.subject, NameOID.COMMON_NAME),
            "organisation": _name(cert.subject, NameOID.ORGANIZATION_NAME),
            "issuer": _name(cert.issuer, NameOID.COMMON_NAME),
            "self_signed": cert.subject == cert.issuer,
            "cert_valid": bool(when and cert.not_valid_before_utc <= when <= cert.not_valid_after_utc),
        }  # fmt: skip
    if not item["signer"]:
        item["signer"] = _string(doc, xref, "V/Name")
    return item
