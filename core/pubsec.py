"""Certificate (public-key) security: PDFs encrypted for recipients' certificates (/Filter /Adobe.PubSec,
SubFilter adbe.pkcs7.s4/s5). MuPDF cannot open them, so pyHanko decrypts the file into plain PDF bytes in
memory, which PyMuPDF then shows; saving encrypts again with the original file's key and recipient list.

pyHanko and cryptography are imported only inside the functions here (never at startup). Qt-free.
The private key comes from a .pfx/.p12 file and its password.
"""
from __future__ import annotations

import io
import os
import warnings

from core.i18n import tr

MARK = b"Adobe.PubSec"


class CertError(Exception):
    """A certificate problem the user can fix (wrong password, wrong file, not a recipient)."""


class Key:
    """A recipient's certificate and private key loaded from a .pfx file. Kept as a document source's
    "password" (core.document), so reopen() copies and saving can decrypt again. After the first successful
    decryption it also holds that file's security handler (file key + recipient list) for saving."""

    def __init__(self, path: str, cert, private_key):
        self.path = path
        self.cert = cert                    # asn1crypto x509.Certificate
        self.private_key = private_key      # asn1crypto keys.PrivateKeyInfo
        self.handler = None                 # pyHanko PubKeySecurityHandler of the last decrypted file

    @property
    def subject(self) -> str:
        name = self.cert.subject.native
        return name.get("common_name") or self.cert.subject.human_friendly


def is_pubsec(path: str) -> bool:
    """True if the file uses certificate security. The /Encrypt dictionary may not sit in an encrypted
    object stream, so its /Filter name is always plain text in the file."""
    try:
        with open(path, "rb") as f:
            tail = b""
            while chunk := f.read(1 << 22):
                if MARK in tail + chunk:
                    return True
                tail = chunk[-len(MARK):]
    except OSError:
        pass
    return False


def _pyhanko():
    """Import pyHanko's PDF modules (first use only; ~0.15 s). Hides cryptography's DSA deprecation warning,
    which pyHanko's signing modules trigger on import (signing is not used)."""
    warnings.filterwarnings("ignore", message="DSA is deprecated")   # also for pyHanko's later lazy imports
    from pyhanko.pdf_utils import reader, writer
    from pyhanko.pdf_utils.crypt import pubkey
    return reader, writer, pubkey


def load_key(path: str, password: str) -> Key:
    """Read a .pfx/.p12 file. Raises CertError with a readable message."""
    from asn1crypto import keys, x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise CertError(tr("cert.err_read", err=e)) from None
    try:
        key, cert, _ = pkcs12.load_key_and_certificates(data, password.encode("utf-8") if password else None)
    except ValueError:      # wrong password and "not a PKCS#12 file" raise the same error
        raise CertError(tr("cert.err_password")) from None
    except Exception:
        raise CertError(tr("cert.err_pfx")) from None
    if key is None or cert is None:
        raise CertError(tr("cert.err_no_key"))
    der = serialization.Encoding.DER
    return Key(path, x509.Certificate.load(cert.public_bytes(der)),
               keys.PrivateKeyInfo.load(key.private_bytes(der, serialization.PrivateFormat.PKCS8,
                                                          serialization.NoEncryption())))


def decrypt(path: str, key: Key) -> bytes:
    """The file decrypted with key, as plain PDF bytes. Raises CertError if key is not a recipient."""
    reader, writer, pubkey = _pyhanko()
    with open(path, "rb") as f:
        data = f.read()
    try:
        r = reader.PdfFileReader(io.BytesIO(data))
        sh = r.security_handler
        if not isinstance(sh, pubkey.PubKeySecurityHandler):
            raise CertError(tr("cert.err_not_pubsec"))
        cred = pubkey.SimpleEnvelopeKeyDecrypter(cert=key.cert, private_key=key.private_key)
        try:
            ok = r.decrypt_pubkey(cred).status != pubkey.AuthStatus.FAILED
        except Exception:      # e.g. a key type pyHanko can't use for this file's recipients
            ok = False
        if not ok:
            raise CertError(tr("cert.err_not_recipient", name=key.subject))
        out = io.BytesIO()
        writer.copy_into_new_writer(r).write(out)
    except CertError:
        raise
    except Exception as e:
        raise CertError(tr("cert.err_decrypt", err=e)) from e
    key.handler = sh
    return out.getvalue()


def encrypt_like(path: str, key: Key) -> None:
    """Encrypt the plain PDF file path in place with the security handler of the file key last decrypted:
    same file key and recipient list, so everyone who could open the original can open the result."""
    if key.handler is None:
        raise CertError(tr("cert.err_not_pubsec"))
    reader, writer, _ = _pyhanko()
    with open(path, "rb") as f:
        data = f.read()
    w = writer.copy_into_new_writer(reader.PdfFileReader(io.BytesIO(data)))
    w._assign_security_handler(key.handler)
    out = io.BytesIO()
    w.write(out)
    tmp = path + ".enc"
    with open(tmp, "wb") as f:
        f.write(out.getvalue())
    os.replace(tmp, path)
