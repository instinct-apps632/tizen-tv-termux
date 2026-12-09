"""Full test suite: units, protocol against a mock TV, install flow, errors."""

import base64
import os
import socket
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tizentv import frames, tvrest
from tizentv.client import SdbClient, SdbConnectError, SdbSyncError
from tizentv.installer import classify_install_reply, inspect_wgt, install, WgtError, InstallRejected
from tizentv.rsakey import RsaKey, load_or_create_key
from tizentv import diag as diag_mod

from tests.mock_tv import MockSdbd

TMP = tempfile.mkdtemp(prefix="tizentv-test-")
KEY_PATH = os.path.join(TMP, "adbkey.json")

# fast key for tests (blob math is size-agnostic; real runs use 2048)
_TEST_KEY = RsaKey.generate(1024)


def fast_key_loader(path=KEY_PATH):
    return _TEST_KEY


def make_client(tv, **kw):
    kw.setdefault("key_loader", fast_key_loader)
    kw.setdefault("timeout", 5.0)
    return SdbClient("127.0.0.1", port=tv.port, **kw)


def make_wgt(app_id="AbCdEf0123.TestApp", signed=True, version="1.2.3"):
    path = os.path.join(TMP, "test.wgt")
    config = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<widget xmlns="http://www.w3.org/ns/widgets" id="http://example/test" version="%s">'
        '<name>TestApp</name>'
        '<application id="%s" package="AbCdEf0123" required_version="2.3"/>'
        "</widget>" % (version, app_id)
    )
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("config.xml", config)
        zf.writestr("index.html", "<html></html>")
        if signed:
            zf.writestr("author-signature.xml", "<Signature></Signature>")
            zf.writestr("signature1.xml", "<Signature></Signature>")
    return path


class TestFrames(unittest.TestCase):
    def test_roundtrip(self):
        raw = frames.encode_frame(frames.CMD_CNXN, 1, 2, b"hello")
        a, b = socket.socketpair()
        try:
            a.sendall(raw)
            cmd, a0, a1, payload = frames.read_frame(b)
            self.assertEqual((cmd, a0, a1, payload), (frames.CMD_CNXN, 1, 2, b"hello"))
        finally:
            a.close(); b.close()

    def test_bad_magic_rejected(self):
        raw = bytearray(frames.encode_frame(frames.CMD_OPEN, 0, 0))
        raw[20] ^= 0xFF
        with self.assertRaises(frames.FrameError):
            frames.decode_header(bytes(raw))

    def test_partial_reads(self):
        raw = frames.encode_frame(frames.CMD_WRTE, 7, 8, b"x" * 100)
        a, b = socket.socketpair()
        try:
            for i in range(0, len(raw), 3):  # drip-feed
                a.sendall(raw[i : i + 3])
            cmd, a0, a1, payload = frames.read_frame(b)
            self.assertEqual(len(payload), 100)
        finally:
            a.close(); b.close()

    def test_banner_has_no_nul(self):
        self.assertNotIn(b"\x00", frames.BANNER)


class TestRsaKey(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = _TEST_KEY

    def test_sign_verifies(self):
        token = b"random-challenge-token"
        sig = self.key.sign_sha1(token)
        from cryptography.hazmat.primitives.asymmetric import rsa, padding
        from cryptography.hazmat.primitives import hashes
        pub = rsa.RSAPublicNumbers(self.key.e, self.key.n).public_key()
        pub.verify(sig, token, padding.PKCS1v15(), hashes.SHA1())  # raises on failure

    def test_blob_layout(self):
        blob = self.key.public_blob()
        bits = self.key.n.bit_length()
        size = bits // 8
        self.assertEqual(len(blob), 4 + 4 + size + size + 4)
        words, n0inv = int.from_bytes(blob[:4], "little"), int.from_bytes(blob[4:8], "little")
        self.assertEqual(words, size // 4)
        self.assertEqual((n0inv * self.key.n) % (1 << 32), (1 << 32) - 1)  # n0inv*n = -1 mod 2^32
        modulus_le = blob[8 : 8 + size]
        self.assertEqual(int.from_bytes(modulus_le, "little"), self.key.n)
        rr = int.from_bytes(blob[8 + size : 8 + 2 * size], "little")
        self.assertEqual(rr, pow(pow(2, bits), 2, self.key.n))
        self.assertEqual(int.from_bytes(blob[-4:], "little"), self.key.e)

    def test_adb_public_key_format(self):
        apk = self.key.adb_public_key()
        self.assertTrue(apk.endswith(b"\x00"))
        b64_part = apk.split(b" ")[0]
        self.assertEqual(base64.b64decode(b64_part), self.key.public_blob())

    def test_save_load(self):
        path = os.path.join(TMP, "k.json")
        self.key.save(path)
        loaded = RsaKey.load(path)
        self.assertEqual((loaded.n, loaded.e, loaded.d), (self.key.n, self.key.e, self.key.d))
        self.assertEqual(loaded.sign_sha1(b"t"), self.key.sign_sha1(b"t"))
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")


class TestProtocol(unittest.TestCase):
    def setUp(self):
        self.tv = None

    def tearDown(self):
        if self.tv:
            self.tv.stop()

    def start_tv(self, **kw):
        self.tv = MockSdbd(**kw)
        self.tv.start()
        return self.tv

    def test_direct_connect(self):
        tv = self.start_tv()
        with make_client(tv) as client:
            self.assertIn("MockTV", client.device_id)
            self.assertEqual(client.max_data, min(frames.DEFAULT_MAX_DATA, tv.maxdata))

    def test_auth_connect_and_signature_valid(self):
        tv = self.start_tv(auth=True)
        with make_client(tv) as client:
            pass
        self.assertIsNotNone(tv.auth_signature)
        self.assertIsNotNone(tv.auth_pubkey)
        # verify the signature the client produced against the pubkey it sent
        from cryptography.hazmat.primitives.asymmetric import rsa, padding
        from cryptography.hazmat.primitives import hashes
        pub = rsa.RSAPublicNumbers(_TEST_KEY.e, _TEST_KEY.n).public_key()
        pub.verify(tv.auth_signature, tv.auth_token, padding.PKCS1v15(), hashes.SHA1())

    def test_resets_then_success(self):
        tv = self.start_tv(resets_before_success=2)
        with make_client(tv, attempts=3, attempt_delay=0.01) as client:
            self.assertIn("MockTV", client.device_id)

    def test_resets_exhausted_raises(self):
        tv = self.start_tv(resets_before_success=5)
        with self.assertRaises(SdbConnectError):
            make_client(tv, attempts=3, attempt_delay=0.01).connect()

    def test_tcp_refused(self):
        with self.assertRaises(SdbConnectError) as ctx:
            SdbClient("127.0.0.1", port=1, attempts=1, key_loader=fast_key_loader).connect()
        self.assertEqual(ctx.exception.stage, "tcp")

    def test_shell_verbs(self):
        tv = self.start_tv()
        with make_client(tv) as client:
            self.assertEqual(client.shell_text("0 getduid").strip(), tv.duid)
            self.assertIn("Jellyfin", client.shell_text("0 vd_applist"))
            self.assertEqual(client.shell_text("0 nonsense_verb"), "")

    def test_capability(self):
        tv = self.start_tv()
        with make_client(tv) as client:
            caps = client.capability()
            self.assertEqual(caps.get("platform_version"), "8.0")

    def test_push_and_install(self):
        tv = self.start_tv()
        wgt = make_wgt()
        with make_client(tv) as client:
            app_id = install(client, wgt)
            self.assertEqual(app_id, "AbCdEf0123.TestApp")
        pushed = list(tv.pushed.values())
        self.assertTrue(pushed and pushed[0] == open(wgt, "rb").read())
        self.assertEqual(tv.installed[0][0], "AbCdEf0123.TestApp")

    def test_push_path_fallback(self):
        tv = self.start_tv(fail_push_prefixes=("/opt/usr/apps/tmp",))
        wgt = make_wgt()
        with make_client(tv) as client:
            app_id = install(client, wgt)
            self.assertEqual(app_id, "AbCdEf0123.TestApp")
        self.assertTrue(any(p.startswith("/home/owner") for p in tv.pushed))

    def test_signature_rejection_classified(self):
        tv = self.start_tv(install_mode="signature_error")
        wgt = make_wgt()
        with make_client(tv) as client:
            with self.assertRaises(InstallRejected) as ctx:
                install(client, wgt)
            self.assertEqual(ctx.exception.kind, "signature")

    def test_launch(self):
        tv = self.start_tv()
        with make_client(tv) as client:
            from tizentv.installer import launch_app
            launch_app(client, "AbCdEf0123.TestApp")
        self.assertEqual(tv.launched, ["AbCdEf0123.TestApp"])

    def test_large_push(self):
        tv = self.start_tv()
        big = os.path.join(TMP, "big.wgt")
        wgt = make_wgt()
        with zipfile.ZipFile(big, "w") as zf:
            with zipfile.ZipFile(wgt) as src:
                for name in src.namelist():
                    zf.writestr(name, src.read(name))
            zf.writestr("blob.bin", os.urandom(300_000))
        with make_client(tv) as client:
            install(client, big)
        self.assertEqual(list(tv.pushed.values())[0], open(big, "rb").read())


class TestWgtInspection(unittest.TestCase):
    def test_signed(self):
        info = inspect_wgt(make_wgt())
        self.assertEqual(info["app_id"], "AbCdEf0123.TestApp")
        self.assertEqual(info["version"], "1.2.3")
        self.assertTrue(info["is_signed"])

    def test_unsigned_detected(self):
        info = inspect_wgt(make_wgt(signed=False))
        self.assertFalse(info["is_signed"])

    def test_not_a_zip(self):
        path = os.path.join(TMP, "junk.wgt")
        with open(path, "w") as fh:
            fh.write("junk")
        with self.assertRaises(WgtError):
            inspect_wgt(path)

    def test_reply_classification(self):
        self.assertEqual(classify_install_reply("install completed")[0], True)
        self.assertEqual(classify_install_reply("signature verification failed")[1], "signature")
        self.assertEqual(classify_install_reply("author certificate not match")[1], "signature")
        self.assertEqual(classify_install_reply("gibberish")[1], "unknown")


class TestDiagAndRest(unittest.TestCase):
    def test_reverse_ip(self):
        self.assertEqual(tvrest.reverse_ip("192.168.1.183"), "183.1.168.192")

    def test_summarize(self):
        info = {"name": "TV", "version": "8.0",
                "device": {"modelName": "UE50DU7100", "DeveloperMode": "1",
                           "DeveloperIP": "183.1.168.192"}}
        s = tvrest.summarize(info)
        self.assertEqual(s["model"], "UE50DU7100")
        self.assertEqual(s["developer_ip"], "183.1.168.192")
        self.assertEqual(s["tizen_version"], "8.0")

    def test_guidance_reversed_ip(self):
        state = {
            "phone_ip": "192.168.1.183", "port": 26101,
            "tcp": {"8001": True, "8002": True, "26101": True},
            "rest": {"developer_ip": "183.1.168.192", "developer_mode": "1"},
            "sdb": {"connected": False, "stage": "handshake",
                    "error": "ConnectionResetError(104, 'Connection reset by peer')"},
        }
        tips = diag_mod.guidance(state)
        self.assertIn("fail_reset", tips)
        self.assertIn("ip_match_reversed", tips)

    def test_guidance_all_good(self):
        state = {
            "phone_ip": "192.168.1.183", "port": 26101,
            "tcp": {"26101": True},
            "rest": {"developer_ip": "192.168.1.183", "developer_mode": "1"},
            "sdb": {"connected": True},
        }
        tips = diag_mod.guidance(state)
        self.assertIn("ok_sdb", tips)
        self.assertIn("ip_match_normal", tips)

    def test_pasteback_has_no_secrets(self):
        block = diag_mod.pasteback_block({
            "phone_ip": "1.2.3.4", "tv_ip": "5.6.7.8", "port": 26101,
            "tcp": {}, "rest": None, "sdb": {"connected": False, "stage": "tcp", "error": "x"},
        })
        self.assertIn("phone_ip=1.2.3.4", block)


if __name__ == "__main__":
    unittest.main(verbosity=1)

class TestDiagRestNone(unittest.TestCase):
    def test_no_devmode_tip_without_rest(self):
        tips = diag_mod.guidance({'phone_ip': '1.2.3.4', 'port': 26101,
                                  'tcp': {'26101': True}, 'rest': None,
                                  'sdb': {'connected': True}})
        self.assertNotIn('devmode_reported_off', tips)
        self.assertIn('ok_sdb', tips)
