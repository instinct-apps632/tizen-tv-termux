"""Samsung signing-certificate provisioning from the phone.

Flow (same mechanism as the Apps2Samsung CLI and Tizen Studio):
1. A loopback listener waits on http://localhost:4794/signin/callback.
2. The tool prints Samsung's official sign-in URL; the user opens it in his
   own browser and signs in directly with Samsung. The password never passes
   through this tool or any chat.
3. Samsung's SignInGate POSTs an auth token (JSON, urlencoded) to the
   loopback listener.
4. The tool generates an RSA-2048 keypair, builds author and distributor
   CSRs (the distributor CSR carries the TV's DUID in subjectAltName), and
   POSTs them to Samsung's developer certificate server (svdca.samsungqbe.com)
   with the token.
5. The signed certificates are exported as author.p12 / distributor.p12 with
   the public Samsung CA chain, ready for wgt_sign.

All crypto plumbing uses the openssl CLI; HTTP is pure-Python urllib.
"""

import json
import os
import secrets
import socket
import socketserver
import subprocess
import threading
import urllib.parse
import urllib.request

SIGN_IN_GATE = (
    "https://account.samsung.com/accounts/"
    "be1dce529476c1a6d407c4c7578c31bd/signInGate"
)
CLIENT_ID = "v285zxnl3h"
CALLBACK_PORT = 4794
CALLBACK_PATH = "/signin/callback"
REDIRECT_URI = "http://localhost:{}{}".format(CALLBACK_PORT, CALLBACK_PATH)

AUTHOR_V3 = "https://svdca.samsungqbe.com/apis/v3/authors"
DISTRIBUTORS_V1 = "https://svdca.samsungqbe.com/apis/v1/distributors"
DISTRIBUTORS_V3 = "https://svdca.samsungqbe.com/apis/v3/distributors"

CA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ca")
AUTHOR_CA_FILE = "vd_tizen_dev_author_ca.cer"
DISTRIBUTOR_CA_FILE = "vd_tizen_dev_public2.crt"  # public privilege level

AUTHOR_CN = "TizenTV-Termux"


class CertError(Exception):
    """Certificate step failed; the message is safe to show the user."""


def build_authorize_url(state):
    return (
        SIGN_IN_GATE
        + "?locale=&clientId=" + CLIENT_ID
        + "&redirect_uri=" + urllib.parse.quote(REDIRECT_URI, safe="")
        + "&state=" + urllib.parse.quote(state, safe="")
        + "&tokenType=TOKEN"
    )


class _CallbackHandler(socketserver.StreamRequestHandler):
    def handle(self):
        # Minimal HTTP/1.1 request read: request line + headers, then body.
        head = b""
        while b"\r\n\r\n" not in head and len(head) < 65536:
            chunk = self.rfile.read1(4096)
            if not chunk:
                break
            head += chunk
        try:
            header_part, _, body = head.partition(b"\r\n\r\n")
            lines = header_part.split(b"\r\n")
            method, path = lines[0].split(b" ")[:2]
            headers = {}
            for line in lines[1:]:
                if b":" in line:
                    k, _, v = line.partition(b":")
                    headers[k.strip().lower()] = v.strip()
            length = int(headers.get(b"content-length", b"0"))
            while len(body) < length:
                chunk = self.rfile.read1(length - len(body))
                if not chunk:
                    break
                body += chunk

            ok = False
            raw_path = path.decode("ascii", "replace")
            if raw_path.startswith(CALLBACK_PATH):
                # Samsung's SignInGate delivers state+code urlencoded in the
                # POST body; accept a GET query too, in case a gate variant
                # or browser turns the callback into a plain redirect.
                query = urllib.parse.urlsplit(raw_path).query
                fields = urllib.parse.parse_qs(query)
                if method == b"POST":
                    for k, v in urllib.parse.parse_qs(
                        body.decode("utf-8", "replace")
                    ).items():
                        fields.setdefault(k, v)
                state = fields.get("state", [None])[0]
                code = fields.get("code", [None])[0]
                if code and state == self.server.expected_state:
                    auth = json.loads(code)
                    self.server.auth_result = auth
                    ok = True
            if ok:
                text = "Sign-in received. You can close this tab and return to Termux."
                status = b"200 OK"
            else:
                text = "Not the sign-in this tool is waiting for."
                status = b"400 Bad Request"
            payload = (
                "<!doctype html><html><body><p style='font-size:200%'>"
                + text
                + "</p></body></html>"
            ).encode("utf-8")
            self.wfile.write(
                b"HTTP/1.1 " + status + b"\r\nContent-Type: text/html; charset=utf-8\r\n"
                + b"Content-Length: " + str(len(payload)).encode() + b"\r\n"
                + b"Connection: close\r\n\r\n" + payload
            )
        except Exception:
            pass
        finally:
            if getattr(self.server, "auth_result", None):
                self.server.got_auth.set()


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    expected_state = ""
    auth_result = None

    def __init__(self, addr, family):
        self.address_family = family
        self.got_auth = threading.Event()
        socketserver.TCPServer.__init__(self, addr, _CallbackHandler)


def wait_for_samsung_login(state, timeout_seconds, on_status):
    """Listen on both loopback stacks for Samsung's token POST.

    Returns the auth dict (access_token, userId, inputEmailID, ...).
    Raises CertError on timeout.
    """
    servers = []
    for family, addr in (
        (socket.AF_INET, ("127.0.0.1", CALLBACK_PORT)),
        (socket.AF_INET6, ("::1", CALLBACK_PORT)),
    ):
        try:
            srv = _Server(addr, family)
        except OSError:
            continue
        srv.expected_state = state
        servers.append(srv)
    if not servers:
        raise CertError("could not open the local sign-in listener")

    got = servers[0].got_auth
    for extra in servers[1:]:
        # share one event/result across both listeners
        extra.got_auth = got

    threads = [threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.3}) for s in servers]
    for t in threads:
        t.daemon = True
        t.start()
    try:
        if not got.wait(timeout_seconds):
            raise CertError("login_timeout")
        for srv in servers:
            if srv.auth_result:
                return srv.auth_result
        raise CertError("login_failed")
    finally:
        for srv in servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass


def _run(args, input_bytes=None):
    proc = subprocess.run(
        args, input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if proc.returncode != 0:
        raise CertError("openssl failed: " + proc.stderr.decode("utf-8", "replace").strip())
    return proc.stdout


def _multipart(fields, file_field, file_name, file_bytes):
    boundary = "----tizentv" + secrets.token_hex(8)
    out = []
    for name, value in fields:
        out.append(
            "--{}\r\nContent-Disposition: form-data; name=\"{}\"\r\n\r\n{}\r\n".format(
                boundary, name, value
            ).encode("utf-8")
        )
    out.append(
        "--{}\r\nContent-Disposition: form-data; name=\"{}\"; filename=\"{}\"\r\n"
        "Content-Type: application/octet-stream\r\n\r\n".format(
            boundary, file_field, file_name
        ).encode("utf-8")
    )
    out.append(file_bytes)
    out.append(b"\r\n--" + boundary.encode() + b"--\r\n")
    return boundary, b"".join(out)


def _post_multipart(url, fields, file_field, file_name, file_bytes, timeout=60):
    boundary, body = _multipart(fields, file_field, file_name, file_bytes)
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:400].decode("utf-8", "replace")
        raise CertError("samsung_server_error:{}:{}".format(e.code, detail))
    except urllib.error.URLError as e:
        raise CertError("network_error:{}".format(e.reason))


def _ensure_pem(cert_bytes, work_path):
    """Save the signed cert as PEM (Samsung may answer PEM or DER)."""
    if cert_bytes.startswith(b"-----BEGIN"):
        pem = cert_bytes
    else:
        pem = _run(["openssl", "x509", "-inform", "DER", "-outform", "PEM"], input_bytes=cert_bytes)
    with open(work_path, "wb") as f:
        f.write(pem)
    return pem


def generate_csrs(key_path, duid, email, openssl="openssl"):
    """Build (author_csr_pem, distributor_csr_pem) matching the SDK formats."""
    author_csr = _run([
        openssl, "req", "-new", "-key", key_path, "-sha256",
        "-subj", "/CN=" + AUTHOR_CN,
    ])
    san = "subjectAltName=URI:URN:tizen:packageid=,URI:URN:tizen:deviceid=" + duid
    distributor_csr = _run([
        openssl, "req", "-new", "-key", key_path, "-sha256",
        "-subj", "/CN=TizenSDK/emailAddress=" + email,
        "-addext", san,
    ])
    return author_csr, distributor_csr


def export_p12(key_path, cert_pem_path, ca_pem_path, out_path, password, openssl="openssl"):
    _run([
        openssl, "pkcs12", "-export",
        "-inkey", key_path,
        "-in", cert_pem_path,
        "-certfile", ca_pem_path,
        "-out", out_path,
        "-passout", "stdin",
    ], input_bytes=password.encode() + b"\n")


def provision_certificate(duid, auth, profile_dir, openssl="openssl", on_step=None,
                          author_url=AUTHOR_V3, dist_v1_url=DISTRIBUTORS_V1,
                          dist_v3_url=DISTRIBUTORS_V3, ca_dir=CA_DIR):
    """Turn a Samsung auth token into a ready signing profile in profile_dir.

    auth: dict from the loopback callback (access_token, userId, inputEmailID).
    Returns the profile dir.
    """
    def step(name):
        if on_step:
            on_step(name)

    token = auth.get("access_token")
    user_id = auth.get("userId")
    email = auth.get("inputEmailID") or auth.get("email") or ""
    if not token or not user_id:
        raise CertError("login_failed")
    if not email:
        raise CertError("email_missing")

    os.makedirs(profile_dir, exist_ok=True)
    os.chmod(profile_dir, 0o700)
    key_path = os.path.join(profile_dir, "key.pem")
    author_p12 = os.path.join(profile_dir, "author.p12")
    distributor_p12 = os.path.join(profile_dir, "distributor.p12")
    password_path = os.path.join(profile_dir, "password.txt")

    step("genkey")
    _run([openssl, "genrsa", "-out", key_path, "2048"])
    os.chmod(key_path, 0o600)

    step("csr")
    author_csr, distributor_csr = generate_csrs(key_path, duid, email, openssl)

    step("post_author")
    signed_author = _post_multipart(
        author_url,
        [("access_token", token), ("user_id", user_id), ("platform", "VD")],
        "csr", "author.csr", author_csr,
    )
    author_pem_path = os.path.join(profile_dir, "signed_author.cer.pem")
    _ensure_pem(signed_author, author_pem_path)

    step("post_distributor")
    fields = [
        ("access_token", token),
        ("user_id", user_id),
        ("privilege_level", "public"),
        ("developer_type", "Individual"),
        ("platform", "VD"),
    ]
    profile_xml = _post_multipart(dist_v1_url, fields, "csr", "distributor.csr", distributor_csr)
    with open(os.path.join(profile_dir, "device-profile.xml"), "wb") as f:
        f.write(profile_xml)
    signed_distributor = _post_multipart(
        dist_v3_url, fields, "csr", "distributor.csr", distributor_csr
    )
    dist_pem_path = os.path.join(profile_dir, "signed_distributor.cer.pem")
    _ensure_pem(signed_distributor, dist_pem_path)

    password = secrets.token_urlsafe(18)
    step("export")
    author_ca = os.path.join(ca_dir, AUTHOR_CA_FILE)
    dist_ca = os.path.join(ca_dir, DISTRIBUTOR_CA_FILE)
    for ca in (author_ca, dist_ca):
        if not os.path.isfile(ca):
            raise CertError("ca_file_missing:" + ca)
    export_p12(key_path, author_pem_path, author_ca, author_p12, password, openssl)
    export_p12(key_path, dist_pem_path, dist_ca, distributor_p12, password, openssl)
    with open(password_path, "w") as f:
        f.write(password)
    os.chmod(password_path, 0o600)
    os.chmod(author_p12, 0o600)
    os.chmod(distributor_p12, 0o600)
    step("done")
    return profile_dir


def load_profile(profile_dir):
    """Return (author_p12, distributor_p12, password) or None if incomplete."""
    author_p12 = os.path.join(profile_dir, "author.p12")
    distributor_p12 = os.path.join(profile_dir, "distributor.p12")
    password_path = os.path.join(profile_dir, "password.txt")
    if not all(os.path.isfile(p) for p in (author_p12, distributor_p12, password_path)):
        return None
    with open(password_path) as f:
        password = f.read().strip()
    return author_p12, distributor_p12, password
