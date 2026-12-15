"""Certificate (public-key) security: PDFs encrypted for recipients' certificates (/Filter /Adobe.PubSec,
SubFilter adbe.pkcs7.s4/s5). MuPDF cannot open them. pyHanko recovers the file key with the recipient's private
key; for AES-256 files (V5, pyHanko's and current Acrobat's default) an incremental update then swaps the
/Encrypt dictionary for a Standard R6 one that wraps the same file key under an empty password (as_standard),
so MuPDF decrypts natively (fast). Other files are decrypted object by object by pyHanko (pure Python: slow
for big files). Saving encrypts again with the original file's key and recipient list (encrypt_like).

pyHanko and cryptography are imported only inside the functions here (never at startup). Qt-free.
The private key comes from a .pfx/.p12 file and its password.
"""
from __future__ import annotations

import hashlib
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

    def __init__(self, path: str, cert, private_key, store=None):
        self.path = path                    # "" for a key of the Windows certificate store
        self.cert = cert                    # asn1crypto x509.Certificate
        self.private_key = private_key      # asn1crypto keys.PrivateKeyInfo, None when Windows keeps the key
        self.store = store                  # core.winstore.StoreCert that decrypts with that key
        self.handlers = {}                  # file (normcase path) -> its pyHanko PubKeySecurityHandler; one key may
                                            # open several files, each with its own recipients

    @property
    def subject(self) -> str:
        return cert_name(self.cert)

    def credential(self, pubkey):
        """The pyHanko EnvelopeKeyDecrypter for this key."""
        if self.store is None:
            return pubkey.SimpleEnvelopeKeyDecrypter(cert=self.cert, private_key=self.private_key)
        return _store_decrypter(pubkey)(self.cert, self.store)


def _store_decrypter(pubkey):
    """An EnvelopeKeyDecrypter whose RSA key stays in Windows (core.winstore). Key agreement (EC) is not
    supported: those recipients fail like a wrong key."""
    class StoreDecrypter(pubkey.EnvelopeKeyDecrypter):
        def __init__(self, cert, store):
            self._cert, self._store = cert, store

        @property
        def cert(self):
            return self._cert

        def decrypt(self, encrypted_key, algo_params):
            name = algo_params["algorithm"].native
            if name == "rsaes_pkcs1v15":
                return self._store.decrypt(encrypted_key)
            if name == "rsaes_oaep":
                params = algo_params["parameters"]
                if params["mask_gen_algorithm"]["parameters"]["algorithm"].native != \
                        params["hash_algorithm"]["algorithm"].native:
                    raise NotImplementedError("OAEP with different hashes")
                return self._store.decrypt(encrypted_key, params["hash_algorithm"]["algorithm"].native)
            raise NotImplementedError(name)

    return StoreDecrypter


def store_keys() -> list[Key]:
    """Keys of the Windows certificate store (CurrentUser\\My) usable here: RSA certificates with a private
    key. Windows decrypts with them, so no password is asked. Empty when there are none or not on Windows."""
    from asn1crypto import x509
    from core import winstore
    out = []
    for sc in winstore.certificates():
        try:
            cert = x509.Certificate.load(sc.der)
            if cert.public_key.algorithm == "rsa":
                out.append(Key("", cert, None, sc))
        except Exception:
            continue
    return out


def remember_key(path: str, password: str) -> bool:
    """Import a .pfx into the Windows certificate store, so later files open without its password.
    False if Windows refused (the file still opened)."""
    from core import winstore
    try:
        winstore.import_pfx(path, password)
        return True
    except (winstore.WinStoreError, OSError, ValueError):
        return False


def cert_name(cert) -> str:
    """The certificate's common name, else its whole subject."""
    return cert.subject.native.get("common_name") or cert.subject.human_friendly


def cert_expiry(cert):
    """The certificate's not-after time (aware datetime)."""
    return cert["tbs_certificate"]["validity"]["not_after"].native


def load_cert(path: str):
    """A recipient's public certificate from a .cer/.crt/.der (DER) or .pem file (the first certificate in it).
    Raises CertError if it can't be read or can't be used for encryption."""
    from asn1crypto import pem, x509
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise CertError(tr("cert.err_read", err=e)) from None
    try:
        if pem.detect(data):
            der = next(d for kind, _, d in pem.unarmor(data, multiple=True) if kind == "CERTIFICATE")
        else:
            der = data
        cert = x509.Certificate.load(der)
        cert.native  # parse everything now, so a damaged file fails here
    except Exception:
        raise CertError(tr("cert.err_cert", name=os.path.basename(path))) from None
    check_cert(cert)
    return cert


def check_cert(cert) -> None:
    """Refuse certificates whose key usage excludes encryption (signing-only certificates, as many personal
    certificates come in pairs) or whose key type pyHanko can't encrypt for."""
    algo = cert.public_key.algorithm
    if algo not in ("rsa", "ec"):
        raise CertError(tr("cert.err_cert_type", name=cert_name(cert)))
    usage = cert.key_usage_value
    if usage is not None:
        need = "key_encipherment" if algo == "rsa" else "key_agreement"
        if need not in usage.native:
            raise CertError(tr("cert.err_cert_usage", name=cert_name(cert)))


def create_identity(pfx_path: str, cer_path: str, name: str, password: str, email: str = "",
                    years: int = 5) -> None:
    """Make a self-signed certificate for certificate security (step 4): RSA 3072, valid for years, usable for
    encryption and signing (KeyUsage digitalSignature, nonRepudiation, keyEncipherment, dataEncipherment, like
    an Acrobat digital ID). Writes the private key + certificate as a .pfx protected by password (AES-256) and
    the public certificate as a .cer (DER) to give to others. Raises CertError if a file can't be written."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    import datetime
    if not name.strip() or not password:
        raise CertError(tr("ident.err_missing"))
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, name.strip())]
    if email.strip():
        attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email.strip()))
    subject = x509.Name(attrs)
    now = datetime.datetime.now(datetime.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - datetime.timedelta(minutes=5))
               .not_valid_after(now + datetime.timedelta(days=365 * max(1, years)))
               .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
               .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=True,
                                            data_encipherment=True, key_agreement=False, key_cert_sign=False,
                                            crl_sign=False, encipher_only=False, decipher_only=False),
                              critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False))
    if email.strip():
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.RFC822Name(email.strip())]),
                                        critical=False)
    cert = builder.sign(key, hashes.SHA256())
    pfx = pkcs12.serialize_key_and_certificates(name.strip().encode("utf-8"), key, cert, None,
                                                serialization.BestAvailableEncryption(password.encode("utf-8")))
    try:
        for path, data in ((pfx_path, pfx), (cer_path, cert.public_bytes(serialization.Encoding.DER))):
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
    except OSError as e:
        raise CertError(tr("cert.err_write", err=e)) from None


def _perms(pk, printing: bool, copying: bool, editing: bool):
    """pyHanko permission flags for the other recipients."""
    P = pk.PubKeyPermissions
    flags = P.ALLOW_ASSISTIVE_TECHNOLOGY | P.TOLERATE_MISSING_PDF_MAC
    if printing:
        flags |= P.ALLOW_PRINTING | P.ALLOW_HIGH_QUALITY_PRINTING
    if copying:
        flags |= P.ALLOW_CONTENT_EXTRACTION
    if editing:
        flags |= P.ALLOW_MODIFICATION_GENERIC | P.ALLOW_ANNOTS_FORM_FILLING | P.ALLOW_FORM_FILLING | P.ALLOW_REASSEMBLY
    return flags


def encrypt_for(path: str, certs: list, own=None, printing: bool = True, copying: bool = True,
                editing: bool = True) -> None:
    """Encrypt the plain PDF file path in place with AES-256 for recipients' certificates (asn1crypto).
    certs get the chosen permissions; own (the author's certificate, optional) every permission. Without a PDF
    MAC (ISO 32004), which older readers such as many Acrobat versions don't know."""
    reader, writer, pk = _pyhanko()
    own_der = own.dump() if own is not None else None
    others = [c for c in {c.dump(): c for c in certs}.values() if c.dump() != own_der]   # no duplicates
    groups = [(c, _perms(pk, printing, copying, editing)) for c in ([others] if others else [])]
    if own is not None:
        P = pk.PubKeyPermissions
        groups.append(([own], P.allow_everything() | P.TOLERATE_MISSING_PDF_MAC))
    if not groups:
        raise CertError(tr("cert.err_no_recipients"))
    sh = pk.PubKeySecurityHandler.build_from_certs(groups[0][0], keylen_bytes=32, perms=groups[0][1],
                                                   pdf_mac=False)
    for group, flags in groups[1:]:
        sh.add_recipients(group, perms=flags)
    with open(path, "rb") as f:
        data = f.read()
    w = writer.copy_into_new_writer(reader.PdfFileReader(io.BytesIO(data)))
    w._assign_security_handler(sh)
    out = io.BytesIO()
    w.write(out)
    tmp = path + ".enc"
    with open(tmp, "wb") as f:
        f.write(out.getvalue())
    os.replace(tmp, path)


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


def decrypt(path: str, key: Key, fast: bool = True) -> bytes:
    """The file decrypted with key, as PDF bytes MuPDF opens (as_standard, or a plain copy when fast is False
    or not possible). Raises CertError if key is not a recipient."""
    reader, writer, pubkey = _pyhanko()
    with open(path, "rb") as f:
        data = f.read()
    try:
        r = reader.PdfFileReader(io.BytesIO(data))
        sh = r.security_handler
        if not isinstance(sh, pubkey.PubKeySecurityHandler):
            raise CertError(tr("cert.err_not_pubsec"))
        cred = key.credential(pubkey)
        try:
            ok = r.decrypt_pubkey(cred).status != pubkey.AuthStatus.FAILED
        except Exception:      # e.g. a key type pyHanko can't use for this file's recipients
            ok = False
        if not ok:
            raise CertError(tr("cert.err_not_recipient", name=key.subject))
        key.handlers[os.path.normcase(os.path.abspath(path))] = sh
        quick = as_standard(data, r, sh, pubkey) if fast else None
        if quick is not None:
            return quick
        out = io.BytesIO()
        writer.copy_into_new_writer(r).write(out)
    except CertError:
        raise
    except Exception as e:
        raise CertError(tr("cert.err_decrypt", err=e)) from e
    return out.getvalue()


def _filters(sh, pubkey) -> list[str] | None:
    """Standard filter names for the stream, string and embedded file filters (StdCF for AES-256, Identity;
    MuPDF accepts no other names), or None if one is neither (no fast path). Streams that name another filter
    in a /Crypt filter (pyHanko's encrypted attachments) can't be read by MuPDF: see attachment()."""
    out = []
    for f in (sh.get_stream_filter(), sh.get_string_filter(), sh.get_embedded_file_filter()):
        if isinstance(f, pubkey.IdentityCryptFilter):
            out.append("Identity")
        elif isinstance(f, pubkey.PubKeyAESCryptFilter) and getattr(f, "keylen", 0) == 32:
            out.append("StdCF")
        else:
            return None
    return out


def eff_only(sh, pubkey) -> bool:
    """True if only embedded files (attachments) are encrypted: the document opens without a certificate."""
    return (isinstance(sh.get_stream_filter(), pubkey.IdentityCryptFilter)
            and isinstance(sh.get_string_filter(), pubkey.IdentityCryptFilter)
            and not isinstance(sh.get_embedded_file_filter(), pubkey.IdentityCryptFilter))


def open_locked_attachments(path: str) -> bytes | None:
    """For a file whose attachments alone are encrypted for certificates: the file made readable by MuPDF
    without any key (as_standard with a random file key: the pages are not encrypted, only the attachments,
    which are then read with pyHanko and a key, see attachment()). None for any other file."""
    reader, _, pubkey = _pyhanko()
    with open(path, "rb") as f:
        data = f.read()
    try:
        r = reader.PdfFileReader(io.BytesIO(data))
        sh = r.security_handler
        if not isinstance(sh, pubkey.PubKeySecurityHandler) or not eff_only(sh, pubkey):
            return None
    except Exception:
        return None
    return as_standard(data, r, sh, pubkey, fk=os.urandom(32))


def attachment(path: str, name: str, key: Key) -> bytes:
    """The decrypted content of attachment name (EmbeddedFiles name tree) of a file with certificate security."""
    reader, _, pubkey = _pyhanko()
    with open(path, "rb") as f:
        r = reader.PdfFileReader(io.BytesIO(f.read()))
    cred = key.credential(pubkey)
    try:
        ok = r.decrypt_pubkey(cred).status != pubkey.AuthStatus.FAILED
    except Exception:
        ok = False
    if not ok:
        raise CertError(tr("cert.err_not_recipient", name=key.subject))
    try:
        spec = _find_name(r.root["/Names"]["/EmbeddedFiles"], name)
        if spec is None:
            raise KeyError(name)
        return spec["/EF"]["/F"].data
    except Exception as e:
        raise CertError(tr("cert.err_decrypt", err=e)) from e


def _find_name(node, name: str, depth: int = 0):
    """Value of name in a PDF name tree (/Names pairs, /Kids)."""
    if depth > 32:
        return None
    if "/Names" in node:
        pairs = node["/Names"]
        for i in range(0, len(pairs) - 1, 2):
            if str(pairs[i]) == name:
                return pairs[i + 1]
    for kid in node.get("/Kids", ()):
        found = _find_name(kid.get_object() if hasattr(kid, "get_object") else kid, name, depth + 1)
        if found is not None:
            return found
    return None


def as_standard(data: bytes, r, sh, pubkey, fk: bytes | None = None) -> bytes | None:
    """The file with an incremental update whose /Encrypt is a Standard R6 dictionary for the same file key and
    an empty user/owner password, so MuPDF opens it natively; None if the file is not AES-256 (V5).

    Why this works: with V5 every string and stream is encrypted with the file key itself (no per-object key),
    and R6 stores the file key wrapped (/UE, /OE), so any key can be given a password. The old /Encrypt object stays in the file, unreferenced. The bytes only live in memory (never on disk).
    fk: the file key (default: the authenticated handler's; a random one for open_locked_attachments)."""
    try:
        if sh.version != pubkey.SecurityHandlerVersion.AES256:
            return None
        names = _filters(sh, pubkey)
        if names is None:
            return None
        if fk is None:
            fk = sh.get_file_encryption_key()
        tr_ = r.trailer
        size = int(tr_["/Size"])
        prev = int(data[data.rindex(b"startxref"):].split()[1])
        ref = lambda o: f"{o.idnum} {o.generation} R"
        parts = [f"/Size {size + 1}/Root {ref(tr_.raw_get('/Root'))}"]
        if "/Info" in tr_:
            parts.append(f"/Info {ref(tr_.raw_get('/Info'))}")
        if "/ID" in tr_:
            ids = tr_.raw_get("/ID")
            # original_bytes: pyHanko returns an ID that happens to decode as text as a TextStringObject
            parts.append("/ID[" + "".join(f"<{bytes(i.original_bytes).hex()}>" for i in ids) + "]")
        parts.append(f"/Encrypt {size} 0 R/Prev {prev}")
    except Exception:
        return None
    body = data if data.endswith(b"\n") else data + b"\n"
    obj = (f"{size} 0 obj\n".encode() + _r6_dict(fk, bool(getattr(sh, "encrypt_metadata", True)), *names)
           + b"\nendobj\n")
    tail = (f"xref\n0 1\n0000000000 65535 f \n{size} 1\n{len(body):010d} 00000 n \n"
            f"trailer\n<<{''.join(parts)}>>\nstartxref\n{len(body) + len(obj)}\n%%EOF\n")
    return body + obj + tail.encode()


def _aes(key: bytes, data: bytes, iv: bytes | None = None) -> bytes:
    """AES encryption without padding: CBC with iv, else ECB."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    enc = Cipher(algorithms.AES(key), modes.CBC(iv) if iv is not None else modes.ECB()).encryptor()
    return enc.update(data) + enc.finalize()


def _hash_r6(password: bytes, salt: bytes, udata: bytes) -> bytes:
    """ISO 32000-2 algorithm 2.B (the R6 password hash)."""
    k = hashlib.sha256(password + salt + udata).digest()
    i = 0
    while True:
        e = _aes(k[:16], (password + k + udata) * 64, k[16:32])
        k = (hashlib.sha256, hashlib.sha384, hashlib.sha512)[sum(e[:16]) % 3](e).digest()
        i += 1
        if i >= 64 and e[-1] <= i - 32:
            return k[:32]


def _r6_dict(fk: bytes, encrypt_metadata: bool, stmf: str, strf: str, eff: str) -> bytes:
    """A Standard security handler dictionary (V5 R6, AES-256) wrapping file key fk with the empty password
    (algorithms 8, 9 and 10 of ISO 32000-2). Permissions: everything (-4)."""
    pw, iv0 = b"", bytes(16)
    vs, ks, ovs, oks = (os.urandom(8) for _ in range(4))
    u = _hash_r6(pw, vs, b"") + vs + ks
    ue = _aes(_hash_r6(pw, ks, b""), fk, iv0)
    o = _hash_r6(pw, ovs, u) + ovs + oks
    oe = _aes(_hash_r6(pw, oks, u), fk, iv0)
    p = -4
    perms = _aes(fk, (p & 0xFFFFFFFF).to_bytes(4, "little") + b"\xff\xff\xff\xff"
                 + (b"T" if encrypt_metadata else b"F") + b"adb" + os.urandom(4))
    h = lambda b: "<" + b.hex() + ">"
    return (f"<</Filter/Standard/V 5/R 6/Length 256/CF<</StdCF<</AuthEvent/DocOpen/CFM/AESV3/Length 32>>>>"
            f"/StmF/{stmf}/StrF/{strf}/EFF/{eff}/O{h(o)}/U{h(u)}/OE{h(oe)}/UE{h(ue)}/Perms{h(perms)}/P {p}"
            f"/EncryptMetadata {'true' if encrypt_metadata else 'false'}>>").encode()


def encrypt_like(path: str, key: Key, source: str) -> None:
    """Encrypt the plain PDF file path in place with the security handler of source, a file decrypted with key:
    same file key and recipient list, so everyone who could open the original can open the result."""
    handler = key.handlers.get(os.path.normcase(os.path.abspath(source)))
    if handler is None:
        raise CertError(tr("cert.err_not_pubsec"))
    reader, writer, _ = _pyhanko()
    with open(path, "rb") as f:
        data = f.read()
    w = writer.copy_into_new_writer(reader.PdfFileReader(io.BytesIO(data)))
    w._assign_security_handler(handler)
    out = io.BytesIO()
    w.write(out)
    tmp = path + ".enc"
    with open(tmp, "wb") as f:
        f.write(out.getvalue())
    os.replace(tmp, path)
