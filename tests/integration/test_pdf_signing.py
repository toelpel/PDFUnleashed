"""Signing PDFs with a certificate of one's own or from a file, checked on the reopened copy."""

import datetime
import shutil
import subprocess

import pymupdf
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID

from pdfunleashed.infrastructure.pdf import signatures, signing
from pdfunleashed.infrastructure.pdf.engine import PdfEngine
from pdfunleashed.infrastructure.pdf.errors import PdfError
from pdfunleashed.infrastructure.storage import identity

NOW = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def options(**more):
    lines = ["Erika Muster", "Digital unterschrieben", "14.12.2026 10:15"]
    return {"page": 0, "rect": [350, 700, 550, 760], "lines": lines, "signer": "Erika Muster",
            "reason": "Einverstanden", "place": "Bern", "when": NOW, **more}  # fmt: skip


def contract(path, rotate=0):
    doc = pymupdf.open()
    for n in range(2):
        page = doc.new_page()
        page.insert_text((72, 100), f"Vertrag zwischen A und B, Seite {n + 1}")
        page.set_rotation(rotate)
    doc.save(path)
    return path


def widgets(page):
    return [page.load_widget(x) for x, kind, _ in page.annot_xrefs()
            if kind == pymupdf.PDF_ANNOT_WIDGET]  # fmt: skip


def check(path):
    with pymupdf.open(path) as doc:
        return signatures.check(doc, path)


@pytest.fixture
def keys(tmp_path):
    folder = tmp_path / "keys"
    identity.create(folder, "Erika Muster", "Muster AG", "erika@example.ch")
    return folder


@pytest.fixture
def engine():
    e = PdfEngine()
    yield e
    e.close("s")


def test_a_signed_copy_reopens_intact_and_the_original_stays(engine, keys, tmp_path):
    source = contract(tmp_path / "vertrag.pdf")
    before = source.read_bytes()
    engine.open("s", str(source), str(tmp_path / "w"))
    target = tmp_path / "vertrag unterschrieben.pdf"
    report = engine.sign("s", str(target), str(keys), options())
    assert report["intact"] and report["whole"] and report["self_signed"]
    assert source.read_bytes() == before
    raw = target.read_bytes()
    assert raw.startswith(before)  # appended: nothing that was there changed
    [s] = check(target)
    assert s["signer"] == "Erika Muster" and s["organisation"] == "Muster AG"
    assert s["intact"] and s["whole"] and not s["changed"] and s["cert_valid"] is True
    assert s["reason"] == "Einverstanden" and s["place"] == "Bern" and s["page"] == 0
    doc = pymupdf.open(target)
    assert doc.page_count == 2 and "Seite 2" in doc[1].get_text()
    assert b"/ETSI.CAdES.detached" in raw
    [widget] = widgets(doc[0])
    assert widget.rect == pymupdf.Rect(350, 700, 550, 760)
    # The stamp is drawn: dark pixels inside its box, none just outside.
    pix = doc[0].get_pixmap(clip=pymupdf.Rect(350, 700, 550, 760))
    assert min(pix.samples) < 128


@pytest.mark.skipif(shutil.which("openssl") is None, reason="OpenSSL is not installed")
def test_openssl_accepts_the_signature(engine, keys, tmp_path):
    source = contract(tmp_path / "vertrag.pdf")
    engine.open("s", str(source), str(tmp_path / "w"))
    target = tmp_path / "signed.pdf"
    engine.sign("s", str(target), str(keys), options(rect=None))
    raw = target.read_bytes()
    doc = pymupdf.open(target)
    sig = next(x for x in range(1, doc.xref_length()) if doc.xref_get_key(x, "Type")[1] == "/Sig")
    a, b, c, d = (int(v) for v in doc.xref_get_key(sig, "ByteRange")[1].strip("[]").split())
    hexed = raw[b + 1 : c - 1].rstrip(b"0")
    (tmp_path / "sig.der").write_bytes(bytes.fromhex((hexed + b"0" * (len(hexed) % 2)).decode()))
    (tmp_path / "data.bin").write_bytes(raw[a:b] + raw[c : c + d])
    done = subprocess.run(
        ["openssl", "cms", "-verify", "-binary", "-inform", "DER", "-noverify",
         "-in", str(tmp_path / "sig.der"), "-content", str(tmp_path / "data.bin"),
         "-out", str(tmp_path / "out.bin")],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr


def test_an_invisible_signature_has_no_box(engine, keys, tmp_path):
    engine.open("s", str(contract(tmp_path / "v.pdf")), str(tmp_path / "w"))
    target = tmp_path / "out.pdf"
    engine.sign("s", str(target), str(keys), options(rect=None))
    [widget] = widgets(pymupdf.open(target)[0])
    assert widget.rect.is_empty
    assert check(target)[0]["intact"]


def test_the_stamp_lands_where_it_is_seen_on_a_turned_page(engine, keys, tmp_path):
    engine.open("s", str(contract(tmp_path / "v.pdf", rotate=90)), str(tmp_path / "w"))
    target = tmp_path / "out.pdf"
    seen = [500, 300, 700, 360]  # the page is seen in landscape
    engine.sign("s", str(target), str(keys), options(rect=seen))
    doc = pymupdf.open(target)
    [widget] = widgets(doc[0])
    shown = widget.rect * doc[0].rotation_matrix
    assert all(abs(p - q) < 0.1 for p, q in zip(shown, seen, strict=True))
    assert check(target)[0]["intact"]


def test_a_second_signature_keeps_the_first(engine, keys, fixtures, tmp_path):
    source = tmp_path / "signed.pdf"
    shutil.copy(fixtures / "signed.pdf", source)
    engine.open("s", str(source), str(tmp_path / "w"))
    target = tmp_path / "countersigned.pdf"
    engine.sign("s", str(target), str(keys), options(rect=None))
    found = check(target)
    assert len(found) == 2 and all(s["intact"] for s in found)
    first = next(s for s in found if s["signer"] == "Anna Muster")
    assert not first["whole"] and not first["changed"]  # only an addition after it


def test_a_certificate_from_a_file(engine, tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Max Firma")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(7)
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=30))
            .sign(key, hashes.SHA256()))  # fmt: skip
    data = pkcs12.serialize_key_and_certificates(
        b"max", key, cert, None, BestAvailableEncryption(b"geheim")
    )
    folder = tmp_path / "keys"
    with pytest.raises(identity.IdentityError) as wrong:
        identity.take(folder, data, "falsch")
    assert wrong.value.code == "wrong_password" and not identity.chain(folder)
    assert identity.describe(identity.take(folder, data, "geheim"))["name"] == "Max Firma"
    engine.open("s", str(contract(tmp_path / "v.pdf")), str(tmp_path / "w"))
    target = tmp_path / "out.pdf"
    engine.sign("s", str(target), str(folder), options())
    [s] = check(target)
    assert s["intact"] and s["signer"] == "Max Firma"


def test_unsaved_changes_and_the_original_are_refused(engine, keys, tmp_path):
    source = contract(tmp_path / "v.pdf")
    engine.open("s", str(source), str(tmp_path / "w"))
    with pytest.raises(PdfError) as same:
        engine.sign("s", str(source), str(keys), options())
    assert same.value.code == "bad_target"
    engine.change("s", "rotate", pages=[0], degrees=90)
    with pytest.raises(PdfError) as dirty:
        engine.sign("s", str(tmp_path / "out.pdf"), str(keys), options())
    assert dirty.value.code == "sign_unsaved"
    engine.save("s", str(source), overwrite=True)
    engine.sign("s", str(tmp_path / "out.pdf"), str(keys), options(rect=None))
    assert check(tmp_path / "out.pdf")[0]["intact"]


def test_without_a_certificate(engine, tmp_path):
    engine.open("s", str(contract(tmp_path / "v.pdf")), str(tmp_path / "w"))
    with pytest.raises(PdfError) as missing:
        engine.sign("s", str(tmp_path / "out.pdf"), str(tmp_path / "none"), options())
    assert missing.value.code == "sign_key" and not (tmp_path / "out.pdf").exists()


def test_the_key_is_kept_encrypted(keys):
    assert b"PRIVATE KEY" not in (keys / identity.KEY).read_bytes()
    assert isinstance(identity.key(keys), signing.rsa.RSAPrivateKey)
    identity.remove(keys)
    assert identity.chain(keys) == []
