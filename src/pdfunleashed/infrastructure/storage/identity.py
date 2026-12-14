"""The certificate for signing PDFs, and its key (ADR-0011).

One identity per Windows user: the certificate (and the chain it came with) as PEM, the private
key encrypted by Windows for this user account (DPAPI). Another account, or a copy of the folder
on another computer, cannot use the key.
"""

from __future__ import annotations

import ctypes
import datetime
import os
import sys
from ctypes import wintypes
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CERTIFICATE, KEY = "certificate.pem", "key.bin"
YEARS = 5
_ENTROPY = b"PDF Unleashed signing key"
Key = rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey


class IdentityError(Exception):
    """Why a certificate cannot be used: ``wrong_password``, ``unreadable``, ``key_type``."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ------------------------------------------------------------------ Windows DPAPI
class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":  # pragma: no cover - the program runs on Windows only
        raise OSError("Windows is needed to keep the key")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    source, _keep = _blob(data)
    entropy, _keep2 = _blob(_ENTROPY)
    out = _Blob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = call(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x1,
              ctypes.byref(out))  # fmt: skip  # 0x1: CRYPTPROTECT_UI_FORBIDDEN
    if not ok:
        raise OSError(ctypes.get_last_error() or "DPAPI failed")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(out.data)


# ------------------------------------------------------------------ the identity
def chain(folder: Path) -> list[x509.Certificate]:
    """The stored certificate first, then the ones that came with it; empty if there is none."""
    try:
        certs = x509.load_pem_x509_certificates((folder / CERTIFICATE).read_bytes())
    except OSError, ValueError:
        return []
    return certs if (folder / KEY).is_file() else []


def key(folder: Path) -> Key:
    raw = _dpapi((folder / KEY).read_bytes(), protect=False)
    loaded = serialization.load_der_private_key(raw, None)
    if not isinstance(loaded, rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey):
        raise IdentityError("key_type")
    return loaded


def create(folder: Path, name: str, organisation: str = "", email: str = "") -> x509.Certificate:
    """A new key and a certificate signed by itself, valid for some years."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    parts = [x509.NameAttribute(NameOID.COMMON_NAME, name.strip())]
    if organisation.strip():
        parts.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organisation.strip()))
    if email.strip():
        parts.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email.strip()))
    subject = x509.Name(parts)
    now = datetime.datetime.now(datetime.UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365 * YEARS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(True, True, False, False, False, False, False, False, False),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False
        )
    )
    if email.strip():
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.RFC822Name(email.strip())]), critical=False
        )
    certificate = builder.sign(private, hashes.SHA256())
    _store(folder, private, [certificate])
    return certificate


def take(folder: Path, data: bytes, password: str) -> x509.Certificate:
    """Keep the certificate and key from a PKCS#12 file (.pfx, .p12)."""
    try:
        private, certificate, extra = pkcs12.load_key_and_certificates(
            data, password.encode() if password else None
        )
    except ValueError as exc:
        text = str(exc).lower()
        raise IdentityError("wrong_password" if "password" in text else "unreadable") from exc
    if private is None or certificate is None:
        raise IdentityError("unreadable")
    if not isinstance(private, rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey):
        raise IdentityError("key_type")
    _store(folder, private, [certificate, *extra])
    return certificate


def remove(folder: Path) -> None:
    for name in (KEY, CERTIFICATE):
        (folder / name).unlink(missing_ok=True)


def _store(folder: Path, private: Key, certs: list[x509.Certificate]) -> None:
    raw = private.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    folder.mkdir(parents=True, exist_ok=True)
    pem = b"".join(c.public_bytes(serialization.Encoding.PEM) for c in certs)
    for name, content in ((KEY, _dpapi(raw, protect=True)), (CERTIFICATE, pem)):
        tmp = folder / f"{name}.tmp"
        tmp.write_bytes(content)
        os.replace(tmp, folder / name)


def describe(certificate: x509.Certificate) -> dict:
    """What a person needs to know about a certificate."""

    def first(oid) -> str:
        values = certificate.subject.get_attributes_for_oid(oid)
        return str(values[0].value) if values else ""

    return {
        "name": first(NameOID.COMMON_NAME) or certificate.subject.rfc4514_string(),
        "organisation": first(NameOID.ORGANIZATION_NAME),
        "email": first(NameOID.EMAIL_ADDRESS),
        "issuer": ", ".join(
            str(a.value) for a in certificate.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
        ),
        "self_signed": certificate.issuer == certificate.subject,
        "until": certificate.not_valid_after_utc.date().isoformat(),
        "expired": certificate.not_valid_after_utc < datetime.datetime.now(datetime.UTC),
    }
