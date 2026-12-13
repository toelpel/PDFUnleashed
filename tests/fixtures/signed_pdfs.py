"""PDFs with real digital signatures, made with a key that exists only for the tests.

The certificate is issued by a made-up authority «Test-CA PDF Unleashed», so the tests also see
a chain; it is valid from 2026 to 2036. Nothing here is a real identity.
"""

from __future__ import annotations

import datetime
from pathlib import Path

import pymupdf
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import Encoding, pkcs7
from cryptography.x509.oid import NameOID

ROOM = 8192  # bytes kept for the signature
WHEN = datetime.datetime(2026, 12, 1, 9, 30, tzinfo=datetime.UTC)
_PLACEHOLDER = b"[1000000000 1111111111 2222222222 3333333333]"


def _name(common: str, org: str = "PDF Unleashed Tests") -> x509.Name:
    return x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, common),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, org),
        x509.NameAttribute(NameOID.COUNTRY_NAME, "CH"),
    ])  # fmt: skip


def _certificate(subject, issuer, key, signer_key, ca: bool):
    start = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(issuer).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start).not_valid_after(start + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .sign(signer_key, hashes.SHA256())
    )  # fmt: skip


def identity(kind: str = "rsa", who: str = "Anna Muster"):
    """A key, its certificate and the authority's certificate."""
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = _name("Test-CA PDF Unleashed")
    ca = _certificate(ca_name, ca_name, ca_key, ca_key, True)
    key = (rsa.generate_private_key(public_exponent=65537, key_size=2048) if kind == "rsa"
           else ec.generate_private_key(ec.SECP256R1()))  # fmt: skip
    cert = _certificate(_name(who), ca_name, key, ca_key, False)
    return key, cert, ca


def _unsigned(text: str) -> bytes:
    """A one-page PDF with an empty signature, written without compressing objects."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), text, fontsize=14)
    sig = doc.get_new_xref()
    doc.update_object(sig, (
        "<</Type/Sig/Filter/Adobe.PPKLite/SubFilter/adbe.pkcs7.detached"
        f"/ByteRange{_PLACEHOLDER.decode()}/Contents<{'00' * ROOM}>"
        "/M(D:20261201093000Z)/Name(Anna Muster)/Reason(Genehmigt)>>"
    ))  # fmt: skip
    field = doc.get_new_xref()
    doc.update_object(field, (
        f"<</Type/Annot/Subtype/Widget/FT/Sig/T(Unterschrift)/V {sig} 0 R"
        f"/Rect[0 0 0 0]/F 132/P {page.xref} 0 R>>"
    ))  # fmt: skip
    doc.xref_set_key(page.xref, "Annots", f"[{field} 0 R]")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"<</SigFlags 3/Fields[{field} 0 R]>>")
    return doc.tobytes(garbage=0, deflate=False, expand=0)


def _sign(data: bytearray, kind: str = "rsa", who: str = "Anna Muster") -> bytes:
    """Fill in the last empty signature of the file."""
    at = data.rindex(_PLACEHOLDER)
    start = data.index(b"/Contents<", at - 2 * ROOM - 200 if at > 2 * ROOM + 200 else 0)
    start = data.rindex(b"/Contents<", 0, data.index(b">", at) + 2 * ROOM + 20)
    start += len(b"/Contents")
    end = data.index(b">", start) + 1
    ranges = [0, start, end, len(data) - end]
    data[at : at + len(_PLACEHOLDER)] = b"[%010d %010d %010d %010d]" % tuple(ranges)
    covered = bytes(data[:start]) + bytes(data[end:])
    key, cert, ca = identity(kind, who)
    der = (
        pkcs7.PKCS7SignatureBuilder().set_data(covered)
        .add_signer(cert, key, hashes.SHA256()).add_certificate(ca)
        .sign(Encoding.DER, [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary,
               pkcs7.PKCS7Options.NoCapabilities])
    )  # fmt: skip
    data[start + 1 : end - 1] = der.hex().encode().ljust(ROOM * 2, b"0")
    return bytes(data)


def signed(text: str = "Vertrag Nr. 2026-17", kind: str = "rsa") -> bytes:
    return _sign(bytearray(_unsigned(text)), kind)


def countersigned(first: bytes, path: Path) -> bytes:
    """A second signature in a revision of its own, as a second person signs."""
    path.write_bytes(first)
    doc = pymupdf.open(path)
    page = doc[0]
    sig = doc.get_new_xref()
    doc.update_object(sig, (
        "<</Type/Sig/Filter/Adobe.PPKLite/SubFilter/adbe.pkcs7.detached"
        f"/ByteRange{_PLACEHOLDER.decode()}/Contents<{'00' * ROOM}>"
        "/M(D:20261202100000Z)/Name(Beat Beispiel)>>"
    ))  # fmt: skip
    field = doc.get_new_xref()
    doc.update_object(field, (
        f"<</Type/Annot/Subtype/Widget/FT/Sig/T(Gegenzeichnung)/V {sig} 0 R"
        f"/Rect[0 0 0 0]/F 132/P {page.xref} 0 R>>"
    ))  # fmt: skip
    old = doc.xref_get_key(page.xref, "Annots")[1].strip("[]")
    doc.xref_set_key(page.xref, "Annots", f"[{old} {field} 0 R]")
    fields = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/Fields")[1].strip("[]")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/Fields", f"[{fields} {field} 0 R]")
    doc.save(path, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP, expand=0)
    doc.close()
    return _sign(bytearray(path.read_bytes()), who="Beat Beispiel")


def build(out: Path) -> None:
    good = signed()
    (out / "signed.pdf").write_bytes(good)
    (out / "signed_ec.pdf").write_bytes(signed(kind="ec"))
    # The reason changed afterwards, in place: the digest no longer matches.
    tampered = good.replace(b"/Reason(Genehmigt)", b"/Reason(Abgelehnt)", 1)
    assert tampered != good
    (out / "signed_tampered.pdf").write_bytes(tampered)
    # Changed after signing, the regular way: a new revision appended to the file.
    later = out / "signed_changed.pdf"
    later.write_bytes(good)
    doc = pymupdf.open(later)
    doc[0].insert_text((72, 140), "Nachtrag: Preis 10% tiefer", fontsize=12)
    doc.save(later, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    doc.close()
    two = out / "signed_twice.pdf"
    two.write_bytes(countersigned(good, two))
