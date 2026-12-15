"""The Windows certificate store (CurrentUser\\My), through ctypes: certificates with a private key, RSA key
decryption by Windows (CNG, or the old CryptoAPI) and importing a .pfx. Used by core.pubsec so files encrypted
for a certificate open without asking for its .pfx password: Windows keeps the key, protected by the user's
account. Standard library only; every function is harmless (empty / False) on other systems."""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

X509_ASN_ENCODING = 0x1
PKCS_7_ASN_ENCODING = 0x10000
CERT_KEY_PROV_INFO_PROP_ID = 2
CERT_KEY_CONTEXT_PROP_ID = 5
CERT_NCRYPT_KEY_HANDLE_PROP_ID = 78
CRYPT_ACQUIRE_CACHE_FLAG = 0x1
CRYPT_ACQUIRE_SILENT_FLAG = 0x40
CRYPT_ACQUIRE_PREFER_NCRYPT_KEY_FLAG = 0x20000
CERT_NCRYPT_KEY_SPEC = 0xFFFFFFFF
NCRYPT_PAD_PKCS1_FLAG = 0x2
NCRYPT_PAD_OAEP_FLAG = 0x4
NCRYPT_SILENT_FLAG = 0x40
CRYPT_OAEP = 0x40
CRYPT_USER_KEYSET = 0x1000
PKCS12_ALWAYS_CNG_KSP = 0x200
PKCS12_NO_PERSIST_KEY = 0x8000
CERT_STORE_ADD_REPLACE_EXISTING = 3
CERT_FIND_EXISTING = 0xD0000


class WinStoreError(Exception):
    pass


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class _CertContext(ctypes.Structure):
    _fields_ = [("dwCertEncodingType", wintypes.DWORD), ("pbCertEncoded", ctypes.POINTER(ctypes.c_ubyte)),
                ("cbCertEncoded", wintypes.DWORD), ("pCertInfo", ctypes.c_void_p), ("hCertStore", ctypes.c_void_p)]


class _OaepInfo(ctypes.Structure):
    _fields_ = [("pszAlgId", wintypes.LPCWSTR), ("pbLabel", ctypes.c_void_p), ("cbLabel", wintypes.ULONG)]


PCTX = ctypes.POINTER(_CertContext)
_dll = {}


def _lib(name: str):
    if name not in _dll:
        lib = ctypes.WinDLL(name, use_last_error=True)
        if name == "crypt32":
            lib.CertOpenSystemStoreW.restype = ctypes.c_void_p
            lib.CertOpenSystemStoreW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            lib.CertCloseStore.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            lib.CertEnumCertificatesInStore.restype = PCTX
            lib.CertEnumCertificatesInStore.argtypes = [ctypes.c_void_p, PCTX]
            lib.CertDuplicateCertificateContext.restype = PCTX
            lib.CertDuplicateCertificateContext.argtypes = [PCTX]
            lib.CertFreeCertificateContext.argtypes = [PCTX]
            lib.CertGetCertificateContextProperty.argtypes = [PCTX, wintypes.DWORD, ctypes.c_void_p,
                                                              ctypes.POINTER(wintypes.DWORD)]
            lib.CryptAcquireCertificatePrivateKey.argtypes = [
                PCTX, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.BOOL)]
            lib.PFXImportCertStore.restype = ctypes.c_void_p
            lib.PFXImportCertStore.argtypes = [ctypes.POINTER(_Blob), wintypes.LPCWSTR, wintypes.DWORD]
            lib.CertAddCertificateContextToStore.argtypes = [ctypes.c_void_p, PCTX, wintypes.DWORD,
                                                             ctypes.POINTER(PCTX)]
        elif name == "ncrypt":
            lib.NCryptDecrypt.restype = ctypes.c_long
            lib.NCryptDecrypt.argtypes = [ctypes.c_size_t, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                          ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                          wintypes.DWORD]
            lib.NCryptFreeObject.argtypes = [ctypes.c_size_t]
        elif name == "advapi32":
            lib.CryptGetUserKey.argtypes = [ctypes.c_size_t, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
            lib.CryptDecrypt.argtypes = [ctypes.c_size_t, ctypes.c_size_t, wintypes.BOOL, wintypes.DWORD,
                                         ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
            lib.CryptDestroyKey.argtypes = [ctypes.c_size_t]
            lib.CryptReleaseContext.argtypes = [ctypes.c_size_t, wintypes.DWORD]
        _dll[name] = lib
    return _dll[name]


class StoreCert:
    """A certificate of a Windows store together with its private key (kept by Windows)."""

    def __init__(self, ctx, store=None):
        self._ctx = ctx                 # duplicated context: ours to free
        self._store = store             # an in-memory store that must outlive the context (import tests)
        self.der = ctypes.string_at(ctx.contents.pbCertEncoded, ctx.contents.cbCertEncoded)

    def __del__(self):
        try:
            if self._ctx:
                _lib("crypt32").CertFreeCertificateContext(self._ctx)
            if self._store:
                _lib("crypt32").CertCloseStore(self._store, 0)
        except Exception:
            pass

    def decrypt(self, data: bytes, oaep_hash: str | None = None) -> bytes:
        """RSA-decrypt data with the private key, PKCS#1 v1.5 or OAEP with oaep_hash ("sha1", "sha256", ...).
        Silent: a key that would show a Windows prompt (strong protection, smart card PIN) fails instead."""
        handle, spec, free = ctypes.c_size_t(), wintypes.DWORD(), wintypes.BOOL()
        if not _lib("crypt32").CryptAcquireCertificatePrivateKey(
                self._ctx, CRYPT_ACQUIRE_CACHE_FLAG | CRYPT_ACQUIRE_SILENT_FLAG | CRYPT_ACQUIRE_PREFER_NCRYPT_KEY_FLAG, None,
                ctypes.byref(handle), ctypes.byref(spec), ctypes.byref(free)):
            raise WinStoreError(f"no private key ({ctypes.get_last_error()})")
        try:
            if spec.value == CERT_NCRYPT_KEY_SPEC:
                return _ncrypt_decrypt(handle.value, data, oaep_hash)
            return _capi_decrypt(handle.value, spec.value, data, oaep_hash)
        finally:
            if free.value:
                if spec.value == CERT_NCRYPT_KEY_SPEC:
                    _lib("ncrypt").NCryptFreeObject(handle.value)
                else:
                    _lib("advapi32").CryptReleaseContext(handle.value, 0)


def _ncrypt_decrypt(key: int, data: bytes, oaep_hash: str | None) -> bytes:
    nc = _lib("ncrypt")
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    if oaep_hash:
        info = _OaepInfo(oaep_hash.upper(), None, 0)      # BCrypt names: SHA1, SHA256, ...
        pad, flags = ctypes.byref(info), NCRYPT_PAD_OAEP_FLAG
    else:
        pad, flags = None, NCRYPT_PAD_PKCS1_FLAG
    out = (ctypes.c_ubyte * len(data))()
    n = wintypes.DWORD()
    status = nc.NCryptDecrypt(key, buf, len(data), pad, out, len(data), ctypes.byref(n), flags | NCRYPT_SILENT_FLAG)
    if status != 0:
        raise WinStoreError(f"NCryptDecrypt failed (0x{status & 0xFFFFFFFF:08x})")
    return bytes(out[:n.value])


def _capi_decrypt(prov: int, spec: int, data: bytes, oaep_hash: str | None) -> bytes:
    """The old CryptoAPI: little-endian input, and only SHA-1 for OAEP."""
    if oaep_hash and oaep_hash.lower() != "sha1":
        raise WinStoreError("OAEP with " + oaep_hash + " needs a CNG key")
    adv = _lib("advapi32")
    key = ctypes.c_size_t()
    if not adv.CryptGetUserKey(prov, spec, ctypes.byref(key)):
        raise WinStoreError(f"CryptGetUserKey failed ({ctypes.get_last_error()})")
    try:
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data[::-1])
        n = wintypes.DWORD(len(data))
        if not adv.CryptDecrypt(key.value, 0, True, CRYPT_OAEP if oaep_hash else 0, buf, ctypes.byref(n)):
            raise WinStoreError(f"CryptDecrypt failed ({ctypes.get_last_error()})")
        return bytes(buf[:n.value])
    finally:
        adv.CryptDestroyKey(key.value)


def _has_key(ctx) -> bool:
    n = wintypes.DWORD()
    crypt = _lib("crypt32")
    return any(crypt.CertGetCertificateContextProperty(ctx, prop, None, ctypes.byref(n))
               for prop in (CERT_KEY_PROV_INFO_PROP_ID, CERT_NCRYPT_KEY_HANDLE_PROP_ID, CERT_KEY_CONTEXT_PROP_ID))


def _certs_of(store, keep_store=False) -> list[StoreCert]:
    crypt = _lib("crypt32")
    out = []
    ctx = crypt.CertEnumCertificatesInStore(store, None)
    while ctx:
        if _has_key(ctx):
            out.append(StoreCert(crypt.CertDuplicateCertificateContext(ctx), store if keep_store and not out else None))
        ctx = crypt.CertEnumCertificatesInStore(store, ctx)
    return out


def certificates() -> list[StoreCert]:
    """Certificates in the user's personal store (CurrentUser\\My) that have a private key."""
    if not IS_WINDOWS:
        return []
    try:
        store = _lib("crypt32").CertOpenSystemStoreW(None, "MY")
        if not store:
            return []
        try:
            return _certs_of(store)
        finally:
            _lib("crypt32").CertCloseStore(store, 0)
    except OSError:
        return []


def _pfx_store(data: bytes, password: str, flags: int):
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    blob = _Blob(len(data), raw)
    return _lib("crypt32").PFXImportCertStore(ctypes.byref(blob), password, flags)


def _legacy_pfx(data: bytes, password: str) -> tuple[bytes, str]:
    """The .pfx re-encoded with the classic 3DES/SHA-1 encryption every Windows version imports (cryptography's
    default AES-256 encoding is not read by older Windows 10 builds), under a random password."""
    from cryptography.hazmat.primitives.serialization import PrivateFormat, pkcs12
    key, cert, extra = pkcs12.load_key_and_certificates(data, password.encode("utf-8") if password else None)
    temp = os.urandom(12).hex()
    enc = (PrivateFormat.PKCS12.encryption_builder()
           .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC).build(temp.encode()))
    return pkcs12.serialize_key_and_certificates(b"Yolong PDF Reader", key, cert, extra, enc), temp


def open_pfx(data: bytes, password: str, persist: bool):
    """An in-memory store holding the .pfx's certificate and key. persist False keeps the key in memory only
    (PKCS12_NO_PERSIST_KEY, used by tests and nothing else)."""
    flags = PKCS12_ALWAYS_CNG_KSP | (CRYPT_USER_KEYSET if persist else PKCS12_NO_PERSIST_KEY)
    store = _pfx_store(data, password, flags)
    if not store:
        data, password = _legacy_pfx(data, password)
        store = _pfx_store(data, password, flags)
    if not store:
        raise WinStoreError(f"PFXImportCertStore failed ({ctypes.get_last_error()})")
    return store


def import_pfx(path: str, password: str) -> None:
    """Add a .pfx's certificate and key to the user's personal store, so it is found without a password
    (like double-clicking the .pfx). The key is not marked exportable. Raises WinStoreError or OSError."""
    if not IS_WINDOWS:
        raise WinStoreError("Windows only")
    with open(path, "rb") as f:
        data = f.read()
    crypt = _lib("crypt32")
    temp = open_pfx(data, password, persist=True)
    try:
        my = crypt.CertOpenSystemStoreW(None, "MY")
        if not my:
            raise WinStoreError(f"CertOpenSystemStore failed ({ctypes.get_last_error()})")
        try:
            added = 0
            ctx = crypt.CertEnumCertificatesInStore(temp, None)
            while ctx:
                if _has_key(ctx):
                    if not crypt.CertAddCertificateContextToStore(my, ctx, CERT_STORE_ADD_REPLACE_EXISTING, None):
                        raise WinStoreError(f"CertAddCertificateContextToStore failed ({ctypes.get_last_error()})")
                    added += 1
                ctx = crypt.CertEnumCertificatesInStore(temp, ctx)
            if not added:
                raise WinStoreError("no certificate with a private key in the file")
        finally:
            crypt.CertCloseStore(my, 0)
    finally:
        crypt.CertCloseStore(temp, 0)


def memory_certificates(data: bytes, password: str) -> list[StoreCert]:
    """The .pfx's certificates as StoreCerts with in-memory keys (tests: the decryption path without touching
    the user's store)."""
    return _certs_of(open_pfx(data, password, persist=False), keep_store=True)
