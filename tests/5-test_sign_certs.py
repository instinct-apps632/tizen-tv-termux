"""Tests for wgt_sign (WGT XML-DSig signing) and certs (Samsung provisioning).

The Samsung certificate server is replaced by an in-process mock that signs
CSRs with a test CA, so no network and no Samsung account are involved.
Signature correctness is checked independently with the openssl CLI: the
RSA-SHA512 signature is verified against the reconstructed canonical
SignedInfo, and every DigestValue is recomputed from the zip contents.
"""

import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
import zipfile
import xml.etree.ElementTree as ET

from tizentv import certs, wgt_sign

OPENSSL = shutil.which("openssl")
HAVE_OPENSSL = OPENSSL is not None

try:
    from lxml import etree

    HAVE_LXML = True
except ImportError:
    HAVE_LXML = False

DSIG = "http://www.w3.org/2000/09/xmldsig#"


def run(args, input_bytes=None):
    proc = subprocess.run(
        args, input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if proc.returncode != 0:
        raise AssertionError(
            "command failed: %s\n%s" % (args, proc.stderr.decode("utf-8", "replace"))
        )
    return proc.stdout


class CaFactory:
    """A tiny test CA that mints keypairs, signs CSRs, and exports p12 files."""

    def __init__(self, workdir):
        self.dir = workdir
        self.ca_key = os.path.join(workdir, "ca.key.pem")
        self.ca_crt = os.path.join(workdir, "ca.crt.pem")
        run([OPENSSL, "genrsa", "-out", self.ca_key, "2048"])
        run([
            OPENSSL, "req", "-x509", "-new", "-key", self.ca_key,
            "-subj", "/CN=Test CA", "-days", "30", "-out", self.ca_crt,
        ])
        self.serial = 1000

    def sign_csr(self, csr_pem, out_path):
        self.serial += 1
        csr_path = os.path.join(self.dir, "in.csr")
        with open(csr_path, "wb") as f:
            f.write(csr_pem)
        run([
            OPENSSL, "x509", "-req", "-in", csr_path,
            "-CA", self.ca_crt, "-CAkey", self.ca_key,
            "-set_serial", str(self.serial), "-days", "30",
            "-copy_extensions", "copyall", "-out", out_path,
        ])
        with open(out_path, "rb") as f:
            return f.read()

    def make_p12(self, out_path, password, cn):
        key = os.path.join(self.dir, cn + ".key.pem")
        crt = os.path.join(self.dir, cn + ".crt.pem")
        run([OPENSSL, "genrsa", "-out", key, "2048"])
        run([OPENSSL, "req", "-new", "-key", key, "-subj", "/CN=" + cn, "-out", cn + ".csr"])
        with open(cn + ".csr", "rb") as f:
            self.sign_csr(f.read(), crt)
        run([
            OPENSSL, "pkcs12", "-export", "-inkey", key, "-in", crt,
            "-certfile", self.ca_crt, "-out", out_path, "-passout", "stdin",
        ], input_bytes=password.encode() + b"\n")


def make_wgt(path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("config.xml", '<?xml version="1.0"?><widget><application package="TestPkg1" id="TestPkg1.App"/></widget>')
        z.writestr("index.html", "<html><body>hello</body></html>")
        z.writestr("icon.png", os.urandom(64))


@unittest.skipUnless(HAVE_OPENSSL, "openssl CLI required")
class WgtSignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ca = CaFactory(self.tmp)
        self.password = "test-pass-123"
        self.author_p12 = os.path.join(self.tmp, "author.p12")
        self.dist_p12 = os.path.join(self.tmp, "distributor.p12")
        self.ca.make_p12(self.author_p12, self.password, "Author")
        self.ca.make_p12(self.dist_p12, self.password, "Distributor")
        self.wgt = os.path.join(self.tmp, "app.wgt")
        make_wgt(self.wgt)

    def _signed(self):
        out = os.path.join(self.tmp, "app-signed.wgt")
        wgt_sign.resign_wgt(
            self.wgt, self.author_p12, self.dist_p12, self.password, output_path=out
        )
        return out

    def test_zip_layout(self):
        out = self._signed()
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
        self.assertEqual(names[0], "author-signature.xml")
        self.assertEqual(names[1], "signature1.xml")
        self.assertEqual(names[2:], ["config.xml", "index.html", "icon.png"])

    def test_signatures_parse_and_digests_match(self):
        out = self._signed()
        with zipfile.ZipFile(out) as z:
            author = z.read("author-signature.xml")
            dist = z.read("signature1.xml")
            originals = {n: z.read(n) for n in ("config.xml", "index.html", "icon.png")}
        for name, sig_bytes, expect_first in (
            ("author", author, None),
            ("dist", dist, "author-signature.xml"),
        ):
            root = ET.fromstring(sig_bytes)
            self.assertEqual(root.tag, "{%s}Signature" % DSIG)
            refs = [
                (r.get("URI"), r.find("{%s}DigestValue" % DSIG).text)
                for r in root.iter("{%s}Reference" % DSIG)
                if r.get("URI") != "#prop"
            ]
            if expect_first:
                self.assertEqual(refs[0][0], expect_first)
                self.assertEqual(
                    refs[0][1],
                    base64.b64encode(hashlib.sha512(author).digest()).decode(),
                )
                refs = refs[1:]
            self.assertEqual([u for u, _ in refs], list(originals))
            for (uri, digest), (name, data) in zip(refs, originals.items()):
                self.assertEqual(uri, name)
                self.assertEqual(
                    digest, base64.b64encode(hashlib.sha512(data).digest()).decode()
                )

    def _pubkey_from_p12(self, p12):
        out = run(
            [OPENSSL, "pkcs12", "-in", p12, "-clcerts", "-nokeys", "-passin", "stdin"],
            input_bytes=self.password.encode() + b"\n",
        )
        pem = re.search(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", out, re.S).group(0)
        pub = run([OPENSSL, "x509", "-pubkey", "-noout"], input_bytes=pem)
        path = os.path.join(self.tmp, "pub.pem")
        with open(path, "wb") as f:
            f.write(pub)
        return path

    def _verify_signature(self, sig_bytes, p12):
        """Independent check: openssl verifies SignatureValue over SignedInfo."""
        root = ET.fromstring(sig_bytes)
        signed_info = root.find("{%s}SignedInfo" % DSIG)
        if HAVE_LXML:
            tree = etree.fromstring(sig_bytes)
            si = tree.find("{%s}SignedInfo" % DSIG)
            canonical = etree.tostring(si, method="c14n", exclusive=True)
        else:
            canonical = wgt_sign._canonical_signedinfo(
                root.get("Id"),
                [
                    (r.get("URI"), r.find("{%s}DigestValue" % DSIG).text)
                    for r in signed_info.iter("{%s}Reference" % DSIG)
                    if r.get("URI") != "#prop"
                ],
                root.find(
                    "{%s}SignedInfo/{%s}Reference[@URI='#prop']/{%s}DigestValue" % (DSIG, DSIG, DSIG)
                ).text,
            )
        sig = base64.b64decode(root.find("{%s}SignatureValue" % DSIG).text)
        sig_path = os.path.join(self.tmp, "sig.bin")
        data_path = os.path.join(self.tmp, "signedinfo.bin")
        with open(sig_path, "wb") as f:
            f.write(sig)
        with open(data_path, "wb") as f:
            f.write(canonical)
        proc = subprocess.run(
            [OPENSSL, "dgst", "-sha512", "-verify", self._pubkey_from_p12(p12),
             "-signature", sig_path, data_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(
            proc.returncode, 0,
            "openssl did not verify the signature: " + proc.stderr.decode(),
        )

    def test_rsa_signature_verifies_author(self):
        out = self._signed()
        with zipfile.ZipFile(out) as z:
            self._verify_signature(z.read("author-signature.xml"), self.author_p12)

    def test_rsa_signature_verifies_distributor(self):
        out = self._signed()
        with zipfile.ZipFile(out) as z:
            self._verify_signature(z.read("signature1.xml"), self.dist_p12)

    def test_prop_object_digest(self):
        out = self._signed()
        with zipfile.ZipFile(out) as z:
            author = z.read("author-signature.xml")
        root = ET.fromstring(author)
        prop_ref = root.find(
            "{%s}SignedInfo/{%s}Reference[@URI='#prop']" % (DSIG, DSIG)
        )
        recorded = prop_ref.find("{%s}DigestValue" % DSIG).text
        expected = base64.b64encode(
            hashlib.sha512(wgt_sign._prop_object("AuthorSignature").encode()).digest()
        ).decode()
        self.assertEqual(recorded, expected)

    def test_resign_replaces_old_signatures(self):
        out = self._signed()
        wgt_sign.resign_wgt(out, self.author_p12, self.dist_p12, self.password)
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
        self.assertEqual(names.count("author-signature.xml"), 1)
        self.assertEqual(names.count("signature1.xml"), 1)
        self.assertEqual(len(names), 5)


class _MockSamsungHandler(http.server.BaseHTTPRequestHandler):
    """Signs CSRs like svdca.samsungqbe.com, with the test CA."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.captured.append((self.path, body))
        m = re.search(rb"\r\n\r\n(-----BEGIN CERTIFICATE REQUEST-----.*?)\r\n--", body, re.S)
        if not m:
            self.send_response(400)
            self.end_headers()
            return
        csr_pem = m.group(1) + b"\n"
        if self.path.endswith("/v1/distributors"):
            payload = b'<?xml version="1.0"?><device-profile duid="OK"/>'
        else:
            payload = self.server.ca.sign_csr(csr_pem, os.path.join(self.server.dir, "signed.pem"))
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@unittest.skipUnless(HAVE_OPENSSL, "openssl CLI required")
class CertProvisioningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ca = CaFactory(self.tmp)
        self.server = http.server.HTTPServer(("127.0.0.1", 0), _MockSamsungHandler)
        self.server.ca = self.ca
        self.server.dir = self.tmp
        self.server.captured = []
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.daemon = True
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

    def _provision(self):
        auth = {
            "access_token": "tok123",
            "userId": "user42",
            "inputEmailID": "user@example.com",
        }
        return certs.provision_certificate(
            "DUID1234567890", auth, os.path.join(self.tmp, "profile"),
            author_url=self.base + "/apis/v3/authors",
            dist_v1_url=self.base + "/apis/v1/distributors",
            dist_v3_url=self.base + "/apis/v3/distributors",
            ca_dir=self.tmp,
        )

    def test_full_flow_creates_loadable_profile(self):
        # CA files provision_certificate needs in ca_dir
        shutil.copy(self.ca.ca_crt, os.path.join(self.tmp, certs.AUTHOR_CA_FILE))
        shutil.copy(self.ca.ca_crt, os.path.join(self.tmp, certs.DISTRIBUTOR_CA_FILE))
        profile_dir = self._provision()
        loaded = certs.load_profile(profile_dir)
        self.assertIsNotNone(loaded)
        author_p12, dist_p12, password = loaded
        for p12 in (author_p12, dist_p12):
            out = run(
                [OPENSSL, "pkcs12", "-in", p12, "-info", "-nokeys", "-passin", "stdin"],
                input_bytes=password.encode() + b"\n",
            )
            self.assertIn(b"-----BEGIN CERTIFICATE-----", out)

    def test_distributor_csr_carries_duid_san(self):
        shutil.copy(self.ca.ca_crt, os.path.join(self.tmp, certs.AUTHOR_CA_FILE))
        shutil.copy(self.ca.ca_crt, os.path.join(self.tmp, certs.DISTRIBUTOR_CA_FILE))
        self._provision()
        dist_posts = [
            body for path, body in self.server.captured if "distributors" in path
        ]
        self.assertEqual(len(dist_posts), 2)  # v1 + v3
        m = re.search(rb"\r\n\r\n(-----BEGIN CERTIFICATE REQUEST-----.*?)\r\n--", dist_posts[0], re.S)
        text = run([OPENSSL, "req", "-text", "-noout"], input_bytes=m.group(1) + b"\n")
        self.assertIn(b"URN:tizen:deviceid=DUID1234567890", text)
        self.assertIn(b"URN:tizen:packageid=", text)

    def test_token_and_userid_sent(self):
        shutil.copy(self.ca.ca_crt, os.path.join(self.tmp, certs.AUTHOR_CA_FILE))
        shutil.copy(self.ca.ca_crt, os.path.join(self.tmp, certs.DISTRIBUTOR_CA_FILE))
        self._provision()
        for path, body in self.server.captured:
            self.assertIn(b'name="access_token"', body)
            self.assertIn(b"tok123", body)
            self.assertIn(b'name="user_id"', body)
            self.assertIn(b"user42", body)

    def test_server_error_raises_cert_error(self):
        self.server.shutdown()
        self.server.server_close()
        err_server = http.server.HTTPServer(("127.0.0.1", 0), _MockSamsungHandler)
        err_server.ca = self.ca
        err_server.dir = self.tmp
        err_server.captured = []

        def refuse(self):
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b"forbidden")

        err_server.RequestHandlerClass = _MockSamsungHandler
        _MockSamsungHandler.do_POST_backup = _MockSamsungHandler.do_POST
        _MockSamsungHandler.do_POST = refuse
        t = threading.Thread(target=err_server.serve_forever)
        t.daemon = True
        t.start()
        try:
            with self.assertRaises(certs.CertError) as ctx:
                certs.provision_certificate(
                    "DUID1", {"access_token": "t", "userId": "u", "inputEmailID": "e@m"},
                    os.path.join(self.tmp, "profile2"),
                    author_url="http://127.0.0.1:%d/apis/v3/authors" % err_server.server_address[1],
                    dist_v1_url="http://x/v1", dist_v3_url="http://x/v3",
                    ca_dir=self.tmp,
                )
            self.assertTrue(str(ctx.exception).startswith("samsung_server_error"))
        finally:
            _MockSamsungHandler.do_POST = _MockSamsungHandler.do_POST_backup
            err_server.shutdown()


class CallbackLoginTests(unittest.TestCase):
    def test_loopback_receives_posted_token(self):
        state = "abc123state"
        result_holder = {}

        def run_login():
            result_holder["auth"] = certs.wait_for_samsung_login(state, 15, None)

        t = threading.Thread(target=run_login)
        t.start()
        import time
        time.sleep(0.7)
        payload = urllib.parse.urlencode({
            "state": state,
            "code": json.dumps({
                "access_token": "tok",
                "userId": "uid",
                "inputEmailID": "e@m.com",
            }),
        }).encode()
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (certs.CALLBACK_PORT, certs.CALLBACK_PATH),
            data=payload, method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
        t.join(20)
        self.assertEqual(result_holder["auth"]["access_token"], "tok")
        self.assertEqual(result_holder["auth"]["userId"], "uid")

    def test_wrong_state_rejected(self):
        state = "right-state"
        result_holder = {}

        def run_login():
            try:
                certs.wait_for_samsung_login(state, 2, None)
            except certs.CertError as exc:
                result_holder["error"] = str(exc)

        t = threading.Thread(target=run_login)
        t.start()
        import time
        time.sleep(0.7)
        payload = urllib.parse.urlencode({
            "state": "wrong-state",
            "code": json.dumps({"access_token": "x"}),
        }).encode()
        req = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (certs.CALLBACK_PORT, certs.CALLBACK_PATH),
            data=payload, method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 400)
        t.join(10)
        self.assertEqual(result_holder.get("error"), "login_timeout")


import urllib.parse

if __name__ == "__main__":
    unittest.main()
