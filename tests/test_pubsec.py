"""Certificate security (/Filter /Adobe.PubSec): open with a .pfx key, wrong key/password errors, saving keeps
the recipients, Save with Password replaces it. Test certificates are generated per run (never real ones).

Run as a script to write sample files for a manual check: python -m tests.test_pubsec <folder>"""
import datetime
import io
import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf

from core import pubsec
from core.document import CertificateRequired, DocumentError, PdfDocument
from core.i18n import set_language, tr
from tests.test_editing import make_pdf

_real_store_keys = pubsec.store_keys


def setUpModule():
    pubsec.store_keys = lambda: []          # the user's own Windows certificates stay out of the tests


def tearDownModule():
    pubsec.store_keys = _real_store_keys

PFX_PASSWORD = "test"


def make_identity(name: str, password: str = PFX_PASSWORD, encipher: bool = True):
    """A self-signed RSA test certificate: (DER certificate, .pfx bytes). encipher False = signing only."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.KeyUsage(True, False, encipher, False, False, False, False, False, False), critical=True)
            .sign(key, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(name.encode(), key, cert, None,
                                                serialization.BestAvailableEncryption(password.encode()))
    return cert.public_bytes(serialization.Encoding.DER), pfx


def encrypt_for(src: str, dst: str, certs, aes256: bool = True) -> None:
    """Encrypt src for the DER certificates with pyHanko (AES-256 = adbe.pkcs7.s5 v5, else AES-128 v4)."""
    from asn1crypto import x509
    reader, writer, pubkey = pubsec._pyhanko()
    from pyhanko.pdf_utils.crypt import SecurityHandlerVersion
    with open(src, "rb") as f:
        w = writer.copy_into_new_writer(reader.PdfFileReader(io.BytesIO(f.read())))
    kw = {} if aes256 else {"version": SecurityHandlerVersion.RC4_OR_AES128, "keylen_bytes": 16}
    w.encrypt_pubkey([x509.Certificate.load(c) for c in certs], pdf_mac=False, **kw)
    with open(dst, "wb") as f:
        w.write(f)


SECRET = b"TOP SECRET attachment body"


def with_attachment(src: str, dst: str, certs, eff_only: bool) -> None:
    """src with attachment secret.txt (SECRET), encrypted for the DER certificates: only the attachment
    (eff_only, Acrobat's "encrypt only file attachments") or everything."""
    from asn1crypto import x509
    reader, writer, pk = pubsec._pyhanko()
    from pyhanko.pdf_utils import embed
    from pyhanko.pdf_utils.crypt.api import CryptFilterConfiguration
    from pyhanko.pdf_utils.generic import NameObject as N
    with open(src, "rb") as f:
        w = writer.copy_into_new_writer(reader.PdfFileReader(io.BytesIO(f.read())))
    certs = [x509.Certificate.load(c) for c in certs]
    if eff_only:
        cf = pk.PubKeyAESCryptFilter(keylen=32, acts_as_default=False)
        cfc = CryptFilterConfiguration({N("/DefEmbeddedFile"): cf}, default_stream_filter=N("/Identity"),
                                       default_string_filter=N("/Identity"), default_file_filter=N("/DefEmbeddedFile"))
        sh = pk.PubKeySecurityHandler(pk.SecurityHandlerVersion.AES256, pk.PubKeyAdbeSubFilter.S5, 32,
                                      crypt_filter_config=cfc)
        cf.set_embedded_only()
        sh.add_recipients(certs)
        w._assign_security_handler(sh)
    else:
        w.encrypt_pubkey(certs, pdf_mac=False)
    embed.embed_file(w, embed.FileSpec(file_spec_string="secret.txt", file_name="secret.txt",
                                       embedded_data=embed.EmbeddedFileObject.from_file_data(w, SECRET)))
    with open(dst, "wb") as f:
        w.write(f)


class Ids:
    """Alice and Bob are recipients, Carol is not."""
    def __init__(self, folder: str):
        self.folder = folder
        for name in ("alice", "bob", "carol"):
            cer, pfx = make_identity(name.title())
            setattr(self, name + "_cer", cer)
            with open(self.pfx(name), "wb") as f:
                f.write(pfx)
        self.plain = os.path.join(folder, "plain.pdf")
        make_pdf(self.plain, 3)
        self.locked = os.path.join(folder, "locked.pdf")
        encrypt_for(self.plain, self.locked, [self.alice_cer, self.bob_cer])

    def pfx(self, name: str) -> str:
        return os.path.join(self.folder, name + ".pfx")

    def key(self, name: str):
        return pubsec.load_key(self.pfx(name), PFX_PASSWORD)


class PubSecTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ids = Ids(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        set_language("en")

    def tearDown(self):
        set_language("ko")

    def out(self, name="out.pdf"):
        return os.path.join(self.tmp.name, name)

    def test_detect(self):
        self.assertTrue(pubsec.is_pubsec(self.ids.locked))
        self.assertFalse(pubsec.is_pubsec(self.ids.plain))
        with self.assertRaises(CertificateRequired):
            PdfDocument(self.ids.locked)

    def test_open_with_key(self):
        for aes256 in (True, False):
            path = self.out(f"v{aes256}.pdf")
            encrypt_for(self.ids.plain, path, [self.ids.alice_cer], aes256)
            doc = PdfDocument(path, self.ids.key("alice"))
            try:
                self.assertEqual(doc.page_count, 3)
                self.assertIn("page 2 marker", doc.page_text(1))
                copy = doc.reopen()          # render/search copies decrypt with the same key
                self.assertIn("page 3 marker", copy.page_text(2))
                copy.close()
            finally:
                doc.close()

    def test_fast_path(self):
        """AES-256 files get a Standard R6 /Encrypt (MuPDF decrypts natively); AES-128 ones are rewritten plain."""
        data = pubsec.decrypt(self.ids.locked, self.ids.key("alice"))
        with open(self.ids.locked, "rb") as f:
            self.assertTrue(data.startswith(f.read()))      # an incremental update only
        self.assertIn(b"/Filter/Standard/V 5/R 6", data[-1500:])
        with pymupdf.open("pdf", data) as d:
            self.assertFalse(d.needs_pass)
            self.assertIn("page 1 marker", d[0].get_text())
        path = self.out("aes128.pdf")
        encrypt_for(self.ids.plain, path, [self.ids.alice_cer], aes256=False)
        data = pubsec.decrypt(path, self.ids.key("alice"))
        self.assertNotIn(b"/Encrypt", data[-300:])
        with pymupdf.open("pdf", data) as d:
            self.assertFalse(d.is_encrypted)

    def test_save_runs_encryption_through_run(self):
        calls = []
        doc = PdfDocument(self.ids.locked, self.ids.key("alice"))
        try:
            doc.save(self.out("run.pdf"), run=lambda fn: (calls.append(1), fn()))
        finally:
            doc.close()
        self.assertEqual(calls, [1])
        self.assertTrue(pubsec.is_pubsec(self.out("run.pdf")))

    def test_attachments_only_encrypted(self):
        """Step 2: the pages open without a certificate; the attachment needs a recipient's key; no saving."""
        path = self.out("eff.pdf")
        with_attachment(self.ids.plain, path, [self.ids.alice_cer], eff_only=True)
        with open(path, "rb") as f:
            self.assertNotIn(SECRET, f.read())
        doc = PdfDocument(path)                       # no CertificateRequired
        try:
            self.assertTrue(doc.attachments_locked)
            self.assertIn("page 2 marker", doc.page_text(1))
            self.assertEqual([n for n, _ in doc.attachments()], ["secret.txt"])
            with self.assertRaises(CertificateRequired):
                doc.attachment_data("secret.txt")
            with self.assertRaises(CertificateRequired):
                doc.attachment_data("secret.txt", self.ids.key("carol"))
            self.assertEqual(doc.attachment_data("secret.txt", self.ids.key("alice")), SECRET)
            copy = doc.reopen()
            self.assertTrue(copy.attachments_locked)
            copy.close()
            with self.assertRaises(DocumentError):
                doc.save(self.out("eff_saved.pdf"))
            doc.export_pages([0], self.out("eff_page.pdf"))   # pages are not encrypted: extracting works
        finally:
            doc.close()

    def test_attachment_of_fully_encrypted_file(self):
        path = self.out("full_att.pdf")
        with_attachment(self.ids.plain, path, [self.ids.alice_cer], eff_only=False)
        doc = PdfDocument(path, self.ids.key("alice"))
        try:
            self.assertFalse(doc.attachments_locked)
            self.assertEqual(doc.attachment_data("secret.txt"), SECRET)
        finally:
            doc.close()
        plain = PdfDocument(self.ids.plain)
        try:
            self.assertEqual(plain.attachments(), [])
            self.assertFalse(plain.attachments_locked)
        finally:
            plain.close()

    def perms_of(self, path, name):
        """pyHanko's permission flags for recipient name of the file path."""
        reader, _, pk = pubsec._pyhanko()
        key = self.ids.key(name)
        with open(path, "rb") as f:
            r = reader.PdfFileReader(io.BytesIO(f.read()))
        res = r.decrypt_pubkey(pk.SimpleEnvelopeKeyDecrypter(cert=key.cert, private_key=key.private_key))
        return res.permission_flags

    def write_cert(self, name, der, pem=False):
        path = self.out(name)
        with open(path, "wb") as f:
            if pem:
                import base64
                b64 = base64.encodebytes(der).decode()
                f.write(f"-----BEGIN CERTIFICATE-----\n{b64}-----END CERTIFICATE-----\n".encode())
            else:
                f.write(der)
        return path

    def test_load_cert(self):
        der = pubsec.load_cert(self.write_cert("bob.cer", self.ids.bob_cer))
        pem = pubsec.load_cert(self.write_cert("bob.pem", self.ids.bob_cer, pem=True))
        self.assertEqual(der.dump(), pem.dump())
        self.assertEqual(pubsec.cert_name(der), "Bob")
        self.assertGreater(pubsec.cert_expiry(der).year, 2026)
        signing, _ = make_identity("Signer", encipher=False)
        with self.assertRaises(pubsec.CertError):
            pubsec.load_cert(self.write_cert("signer.cer", signing))
        with self.assertRaises(pubsec.CertError):
            pubsec.load_cert(self.ids.plain)            # not a certificate

    def test_export_encrypted(self):
        """Step 3: Bob may print but not copy or edit; Alice (own certificate) may do everything; Carol can't open."""
        from asn1crypto import x509
        path = self.out("for_bob.pdf")
        doc = PdfDocument(self.ids.plain)
        try:
            doc.rotate([0], 90)                       # edits are included
            ran = []
            doc.export_encrypted(path, [x509.Certificate.load(self.ids.bob_cer)],
                                 own=self.ids.key("alice").cert, run=lambda fn: (ran.append(1), fn()),
                                 printing=True, copying=False, editing=False)
            self.assertEqual(ran, [1])
            self.assertTrue(doc.modified)             # the document itself is unchanged
            with self.assertRaises(DocumentError):
                doc.export_encrypted(self.ids.plain, [x509.Certificate.load(self.ids.bob_cer)])
        finally:
            doc.close()
        self.assertTrue(pubsec.is_pubsec(path))
        for name in ("alice", "bob"):
            d = PdfDocument(path, self.ids.key(name))
            try:
                self.assertEqual(d.page_count, 3)
                self.assertEqual(d.page_size(0)[0] > d.page_size(0)[1], True)   # rotated page kept
                self.assertIn("page 2 marker", d.page_text(1))
            finally:
                d.close()
        with self.assertRaises(CertificateRequired):
            PdfDocument(path, self.ids.key("carol"))
        P = pubsec._pyhanko()[2].PubKeyPermissions
        bob = self.perms_of(path, "bob")
        self.assertIn(P.ALLOW_PRINTING, bob)
        self.assertNotIn(P.ALLOW_CONTENT_EXTRACTION, bob)
        self.assertNotIn(P.ALLOW_MODIFICATION_GENERIC, bob)
        alice = self.perms_of(path, "alice")
        self.assertIn(P.ALLOW_CONTENT_EXTRACTION, alice)
        self.assertIn(P.ALLOW_ENCRYPTION_CHANGE, alice)

    def test_create_identity(self):
        """Step 4: a new certificate encrypts and decrypts; the .cer is public only."""
        pfx, cer = self.out("민수.pfx"), self.out("민수.cer")
        pubsec.create_identity(pfx, cer, "김민수", "secret1", "minsu@example.com", years=2)
        key = pubsec.load_key(pfx, "secret1")
        self.assertEqual(key.subject, "김민수")
        cert = pubsec.load_cert(cer)              # usable as a recipient (key usage allows encryption)
        self.assertEqual(cert.dump(), key.cert.dump())
        self.assertEqual(pubsec.cert_expiry(cert).year - datetime.date.today().year, 2)
        with self.assertRaises(pubsec.CertError):
            pubsec.load_key(pfx, "wrong")
        path = self.out("for_minsu.pdf")
        doc = PdfDocument(self.ids.plain)
        try:
            doc.export_encrypted(path, [cert])
        finally:
            doc.close()
        d = PdfDocument(path, key)
        try:
            self.assertIn("page 1 marker", d.page_text(0))
        finally:
            d.close()
        with self.assertRaises(pubsec.CertError):
            pubsec.create_identity(self.out("x.pfx"), self.out("x.cer"), " ", "secret1")

    def test_errors(self):
        with self.assertRaises(CertificateRequired) as cm:
            PdfDocument(self.ids.locked, self.ids.key("carol"))
        self.assertEqual(str(cm.exception), tr("cert.err_not_recipient", name="Carol"))
        with self.assertRaises(pubsec.CertError) as cm:
            pubsec.load_key(self.ids.pfx("alice"), "wrong")
        self.assertEqual(str(cm.exception), tr("cert.err_password"))
        with self.assertRaises(pubsec.CertError):
            pubsec.load_key(self.ids.plain, "")             # not a .pfx
        with self.assertRaises(pubsec.CertError):
            pubsec.load_key(self.out("missing.pfx"), "x")

    def test_save_keeps_recipients(self):
        doc = PdfDocument(self.ids.locked, self.ids.key("alice"))
        try:
            doc.delete([0])
            doc.save(self.out("kept.pdf"))                  # select() path
            self.assertEqual(doc.page_count, 2)             # reopened from the saved file with the same key
            doc.insert_blank(2, (595, 842))
            doc.save(self.out("kept2.pdf"))                 # _build() path
        finally:
            doc.close()
        for name, pages in (("kept.pdf", 2), ("kept2.pdf", 3)):
            with self.assertRaises(CertificateRequired):
                PdfDocument(self.out(name))
            other = PdfDocument(self.out(name), self.ids.key("bob"))   # the other recipient still opens it
            self.assertEqual(other.page_count, pages)
            other.close()

    def test_save_keeps_each_files_own_recipients(self):
        """One key opened two files with different recipients: each is saved for its own."""
        key = self.ids.key("alice")
        with_carol = self.out("with_carol.pdf")
        carol = self.ids.key("carol").cert
        shutil.copy(self.ids.plain, with_carol)
        pubsec.encrypt_for(with_carol, [carol], key.cert)
        doc, other = PdfDocument(self.ids.locked, key), PdfDocument(with_carol, key)
        try:
            doc.rotate([0], 90)
            doc.save(self.out("first.pdf"))
            doc.rotate([0], 90)
            doc.save(self.out("first.pdf"))                 # again, now from the saved file
        finally:
            doc.close()
            other.close()
        PdfDocument(self.out("first.pdf"), self.ids.key("bob")).close()
        with self.assertRaises(CertificateRequired):
            PdfDocument(self.out("first.pdf"), self.ids.key("carol"))

    def test_save_with_password_replaces_certificate(self):
        doc = PdfDocument(self.ids.locked, self.ids.key("alice"))
        try:
            self.assertTrue(doc.has_password)
            doc.save(self.out("plainout.pdf"), "")
            self.assertIsNone(doc.cert_key)
            doc.save(self.out("pw.pdf"), "secret")
        finally:
            doc.close()
        with pymupdf.open(self.out("plainout.pdf")) as d:
            self.assertFalse(d.needs_pass)
        with pymupdf.open(self.out("pw.pdf")) as d:
            self.assertTrue(d.needs_pass)
            self.assertTrue(d.authenticate("secret"))


class WindowTest(unittest.TestCase):
    """MainWindow asks for the certificate until it opens the file; a key opens later files without asking."""

    def test_open_asks_once(self):
        from PySide6.QtWidgets import QApplication
        from app.main_window import MainWindow
        from app.settings import Settings
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            ids = Ids(folder)
            second = os.path.join(folder, "second.pdf")
            encrypt_for(ids.plain, second, [ids.bob_cer])
            win = MainWindow(Settings(os.path.join(folder, "s.ini")))
            answers = [(ids.pfx("carol"), PFX_PASSWORD), (ids.pfx("bob"), "bad"), (ids.pfx("bob"), PFX_PASSWORD)]
            asked = []

            def ask(filename, pfx, error):
                asked.append((filename, error))
                return answers.pop(0) if answers else None
            win.ask_certificate = ask
            try:
                self.assertTrue(win.open_path(ids.locked))
                self.assertEqual(len(asked), 3)
                self.assertEqual(asked[0][1], "")
                self.assertTrue(asked[1][1] and asked[2][1])          # errors shown on the retries
                self.assertEqual(win.settings.cert_path(), ids.pfx("bob"))
                self.assertTrue(win.open_path(second))               # Bob's key is reused
                self.assertEqual(len(asked), 3)
                self.assertEqual(win.view.document().page_count, 3)
            finally:
                for v in win.views():
                    v.document().history.clear()
                win.close()


class StoreTest(unittest.TestCase):
    """Keys kept by Windows (core.winstore): a .pfx imported into an in-memory store (key never persisted)
    decrypts like the .pfx itself; the window tries store keys before asking, and the dialog's "remember"
    answer adds the .pfx to Windows (replaced here: the user's store is never touched)."""

    @unittest.skipUnless(sys.platform == "win32", "Windows certificate store")
    def test_store_key_opens(self):
        from asn1crypto import x509
        from core import winstore
        with tempfile.TemporaryDirectory() as folder:
            ids = Ids(folder)
            keys = {}
            for name in ("alice", "carol"):
                with open(ids.pfx(name), "rb") as f:
                    sc = winstore.memory_certificates(f.read(), PFX_PASSWORD)[0]
                keys[name] = pubsec.Key("", x509.Certificate.load(sc.der), None, sc)
            doc = PdfDocument(ids.locked, keys["alice"])
            try:
                self.assertEqual(doc.page_count, 3)
            finally:
                doc.close()
            with self.assertRaises(CertificateRequired):
                PdfDocument(ids.locked, keys["carol"])

    def test_window_uses_store_and_remembers(self):
        from PySide6.QtWidgets import QApplication
        from app.main_window import MainWindow
        from app.settings import Settings
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            ids = Ids(folder)
            win = MainWindow(Settings(os.path.join(folder, "s.ini")))
            remembered = []
            win.remember_certificate = lambda pfx, pw: remembered.append((pfx, pw))
            win.ask_certificate = lambda *a, **k: (ids.pfx("bob"), PFX_PASSWORD, True)
            try:
                self.assertTrue(win.open_path(ids.locked))
                self.assertEqual(remembered, [(ids.pfx("bob"), PFX_PASSWORD)])
                self.assertTrue(win.settings.cert_remember())
                win.close_tab(0)
                win._cert_keys.clear()
                win._store_keys = [ids.key("alice")]           # stands in for a key found in Windows
                win.ask_certificate = lambda *a, **k: self.fail("asked for a certificate")
                self.assertTrue(win.open_path(ids.locked))
            finally:
                for v in win.views():
                    v.document().history.clear()
                win.close()


class AttachmentWindowTest(unittest.TestCase):
    """Step 2 in the window: an attachments-only file opens without asking; saving its attachment asks once."""

    def test_open_and_save_attachment(self):
        from PySide6.QtWidgets import QApplication
        from app.main_window import MainWindow
        from app.settings import Settings
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            ids = Ids(folder)
            path = os.path.join(folder, "eff.pdf")
            with_attachment(ids.plain, path, [ids.bob_cer], eff_only=True)
            win = MainWindow(Settings(os.path.join(folder, "s.ini")))
            asked = []

            def ask(filename, pfx, error, prompt="cert.prompt"):
                asked.append(prompt)
                return (ids.pfx("bob"), PFX_PASSWORD)
            win.ask_certificate = ask
            try:
                self.assertTrue(win.open_path(path))
                self.assertEqual(asked, [])                       # pages open without a certificate
                self.assertEqual(win.attach_panel.names(), ["secret.txt"])
                self.assertTrue(win.side_tabs.isTabVisible(win.side_tabs.indexOf(win.attach_panel)))
                win.open_path(ids.plain)                          # no attachments: no tab
                self.assertFalse(win.side_tabs.isTabVisible(win.side_tabs.indexOf(win.attach_panel)))
                win.tabs.setCurrentIndex(0)
                self.assertTrue(win.attach_panel.note.isVisibleTo(win.attach_panel))
                out = os.path.join(folder, "out.txt")
                self.assertTrue(win.save_attachment("secret.txt", out))
                self.assertEqual(asked, ["cert.prompt_attach"])
                with open(out, "rb") as f:
                    self.assertEqual(f.read(), SECRET)
                self.assertTrue(win.save_attachment("secret.txt", out))   # the key is reused
                self.assertEqual(len(asked), 1)
            finally:
                for v in win.views():
                    v.document().history.clear()
                win.close()


class EncryptWindowTest(unittest.TestCase):
    """Step 3 in the window: File > Encrypt with Certificates."""

    def test_encrypt_with_certificates(self):
        from PySide6.QtWidgets import QApplication
        from app.main_window import MainWindow
        from app.settings import Settings
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            ids = Ids(folder)
            bob_cer = os.path.join(folder, "bob.cer")
            with open(bob_cer, "wb") as f:
                f.write(ids.bob_cer)
            signer = os.path.join(folder, "signer.cer")
            with open(signer, "wb") as f:
                f.write(make_identity("Signer", encipher=False)[0])
            settings = Settings(os.path.join(folder, "s.ini"))
            win = MainWindow(settings)
            answers = [
                {"recipients": [signer], "own": False, "own_path": "", "own_pw": "",
                 "print": True, "copy": False, "edit": False},
                {"recipients": [bob_cer], "own": True, "own_path": ids.pfx("alice"), "own_pw": "wrong",
                 "print": True, "copy": False, "edit": False},
                {"recipients": [bob_cer], "own": True, "own_path": ids.pfx("alice"), "own_pw": PFX_PASSWORD,
                 "print": True, "copy": False, "edit": False},
            ]
            errors = []

            def ask(spec, error):
                errors.append(error)
                return answers.pop(0)
            win.ask_recipients = ask
            out = os.path.join(folder, "for_bob.pdf")
            try:
                self.assertTrue(win.open_path(ids.plain))
                self.assertTrue(win.encrypt_with_certificates(out))
                self.assertEqual(errors[0], "")
                self.assertIn("Signer", errors[1])                # signing-only certificate refused
                self.assertEqual(errors[2], tr("cert.err_password"))
                self.assertEqual(win.view.document().path, ids.plain)   # the tab stays on the original
                saved = settings.recipients()
                self.assertEqual(saved["recipients"], [bob_cer])
                self.assertNotIn("own_pw", saved)                 # never the password
                # Alice's key is now loaded: opening the result asks nothing
                win.ask_certificate = lambda *a, **k: self.fail("asked for a certificate")
                self.assertTrue(win.open_path(out))
                self.assertEqual(win.view.document().page_count, 3)
            finally:
                for v in win.views():
                    v.document().history.clear()
                win.close()


class CreateWindowTest(unittest.TestCase):
    def test_create_certificate(self):
        from PySide6.QtWidgets import QApplication
        from app.main_window import MainWindow
        from app.settings import Settings
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(os.path.join(folder, "s.ini"))
            win = MainWindow(settings)
            notes = []
            win.ask_identity = lambda: {"name": "Dana", "email": "", "password": "secret1", "years": 5}
            win.ask_identity_path = lambda name: os.path.join(folder, name)     # ".pfx" added
            win.notify = notes.append
            try:
                pfx = win.create_certificate()
                self.assertEqual(pfx, os.path.join(folder, "Dana.pfx"))
                self.assertTrue(os.path.exists(os.path.join(folder, "Dana.cer")))
                self.assertEqual(settings.cert_path(), pfx)
                self.assertEqual([k.subject for k in win._cert_keys], ["Dana"])   # usable without a password
                self.assertEqual(len(notes), 1)
                win.confirm_overwrite = lambda paths: False                       # .cer exists: keep it
                self.assertIsNone(win.create_certificate())
            finally:
                win.close()


def write_samples(folder: str) -> None:
    """Sample files for a manual check in the app or in Adobe Acrobat (password of every .pfx: "test")."""
    os.makedirs(folder, exist_ok=True)
    ids = Ids(folder)
    for name in ("alice", "bob", "carol"):
        with open(os.path.join(folder, name + ".cer"), "wb") as f:
            f.write(getattr(ids, name + "_cer"))
    with_attachment(ids.plain, os.path.join(folder, "attachment_locked.pdf"), [ids.alice_cer], eff_only=True)
    with open(os.path.join(folder, "signer.cer"), "wb") as f:       # signing only: refused as a recipient
        f.write(make_identity("Signer", encipher=False)[0])
    print("Written to", folder, "- locked.pdf opens with alice.pfx or bob.pfx, not carol.pfx;",
          "attachment_locked.pdf opens freely, its attachment needs alice.pfx")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        write_samples(sys.argv[1])
    else:
        unittest.main()
