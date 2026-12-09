"""A mock Samsung TV sdbd for protocol testing.

Implements the wire behavior documented in the reference client:
- optional mid-handshake resets (sdbd drops fresh connections),
- direct CNXN reply or AUTH TOKEN -> SIGNATURE/PUBLICKEY flow,
- OPEN/OKAY/WRTE/CLSE channels,
- the whitelisted shell verbs (getduid, vd_applist, vd_appinstall,
  was_execute, rmfile) with realistic replies,
- capability service,
- sync push (SEND/DATA/DONE -> OKAY or FAIL).
"""

import socket
import struct
import threading

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tizentv import frames

HEADER = struct.Struct("<6I")


def _read_exact(conn, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return bytes(buf)


def _read_frame(conn):
    cmd, a0, a1, dlen, dsum, magic = HEADER.unpack(_read_exact(conn, 24))
    payload = _read_exact(conn, dlen) if dlen else b""
    return cmd, a0, a1, payload


def _send_frame(conn, cmd, a0, a1, payload=b""):
    conn.sendall(frames.encode_frame(cmd, a0, a1, payload))


class MockSdbd(threading.Thread):
    def __init__(
        self,
        auth=False,
        resets_before_success=0,
        fail_push_prefixes=(),
        install_mode="ok",  # ok | signature_error | fail
        apps=None,
        duid="MOCKDUID12345",
        tizen_version="8.0",
        maxdata=65536,
        auth_token=b"0123456789abcdef0123",
    ):
        super().__init__(daemon=True)
        self.auth = auth
        self.resets_left = resets_before_success
        self.fail_push_prefixes = tuple(fail_push_prefixes)
        self.install_mode = install_mode
        self.apps = apps if apps is not None else [
            "AbCdEf0123.Jellyfin\tJellyfin\t1.0",
            "XxYyZz9999.YouTube\tYouTube\t2.3",
        ]
        self.duid = duid
        self.tizen_version = tizen_version
        self.maxdata = maxdata
        self.auth_token = auth_token
        self.pushed = {}  # remote_path -> bytes
        self.installed = []  # (app_id, remote_path)
        self.launched = []
        self.auth_pubkey = None
        self.auth_signature = None
        self._srv = socket.socket()
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = self._srv.getsockname()[1]
        self._stop = threading.Event()

    def run(self):
        self._srv.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                if self.resets_left > 0:
                    self.resets_left -= 1
                    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    conn.close()
                    continue
                self._session(conn)
            except (EOFError, ConnectionError, OSError):
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self):
        self._stop.set()
        try:
            self._srv.close()
        except OSError:
            pass

    # ------------------------------------------------------------

    def _session(self, conn):
        conn.settimeout(10)
        cmd, a0, a1, payload = _read_frame(conn)
        assert cmd == frames.CMD_CNXN, f"expected CNXN, got {cmd:#x}"
        assert payload == frames.BANNER, f"bad banner: {payload!r}"

        if self.auth:
            got_sig = False
            got_key = False
            while not (got_sig and got_key):
                _send_frame(conn, frames.CMD_AUTH, frames.AUTH_TOKEN, 0, self.auth_token)
                cmd, a0, a1, payload = _read_frame(conn)
                assert cmd == frames.CMD_AUTH
                if a0 == frames.AUTH_SIGNATURE:
                    self.auth_signature = payload
                    got_sig = True
                elif a0 == frames.AUTH_PUBLICKEY:
                    self.auth_pubkey = payload
                    got_key = True

        _send_frame(
            conn, frames.CMD_CNXN, frames.A_VERSION, self.maxdata,
            f"device::MockTV Tizen {self.tizen_version}".encode(),
        )

        channels = {}
        while True:
            cmd, a0, a1, payload = _read_frame(conn)
            if cmd == frames.CMD_OPEN:
                remote = 1000 + a0
                channels[a0] = remote
                service = payload.rstrip(b"\x00").decode("utf-8", "replace")
                handler = self._service_handler(service)
                if handler is None:
                    _send_frame(conn, frames.CMD_CLSE, remote, a0)
                    continue
                _send_frame(conn, frames.CMD_OKAY, remote, a0)
                handler(conn, remote, a0, channels)
            elif cmd == frames.CMD_CLSE:
                if a0 in channels:
                    _send_frame(conn, frames.CMD_CLSE, channels[a0], a0)
                    del channels[a0]
            elif cmd == frames.CMD_WRTE:
                if a0 in channels:
                    _send_frame(conn, frames.CMD_OKAY, channels[a0], a0)

    # ------------------------------------------------------------

    def _service_handler(self, service):
        if service.startswith("shell:"):
            return self._make_shell_handler(service[len("shell:"):])
        if service.rstrip(":") == "capability":
            return self._capability_handler
        if service.rstrip(":") == "sync":
            return self._sync_handler
        return None

    def _expect_okay(self, conn, remote, local, channels):
        """Read frames until the OKAY for our write; dispatch strays like a real sdbd."""
        while True:
            cmd, a0, a1, payload = _read_frame(conn)
            if cmd == frames.CMD_OKAY and a0 == local and a1 == remote:
                return
            if cmd == frames.CMD_CLSE:
                if a0 in channels:
                    _send_frame(conn, frames.CMD_CLSE, channels[a0], a0)
                    del channels[a0]
            elif cmd == frames.CMD_WRTE and a0 in channels:
                _send_frame(conn, frames.CMD_OKAY, channels[a0], a0)

    def _reply_and_close(self, conn, remote, local, data, channels):
        if data:
            _send_frame(conn, frames.CMD_WRTE, remote, local, data)
            self._expect_okay(conn, remote, local, channels)
        _send_frame(conn, frames.CMD_CLSE, remote, local)

    def _make_shell_handler(self, command):
        def handler(conn, remote, local, channels):
            reply = self._shell_reply(command)
            self._reply_and_close(conn, remote, local, reply, channels)
            channels.pop(local, None)
        return handler

    def _shell_reply(self, command):
        if command == "0 getduid":
            return (self.duid + "\n").encode()
        if command == "0 vd_applist":
            return ("\n".join(self.apps) + "\n").encode()
        if command.startswith("0 vd_appinstall "):
            parts = command.split(" ")
            app_id, remote_path = parts[2], parts[3]
            if remote_path not in self.pushed:
                return b"vd_appinstall failed: -004 file not found\n"
            if self.install_mode == "signature_error":
                return (b"vd_appinstall failed: -011 error occurred during install: "
                        b"signature verification failed: author certificate not match\n")
            if self.install_mode == "fail":
                return b"vd_appinstall failed: -999 unknown failure\n"
            self.installed.append((app_id, remote_path))
            return b"processing...\ninstall completed\n"
        if command.startswith("0 was_execute "):
            app_id = command.split(" ", 2)[2]
            self.launched.append(app_id)
            if app_id == "probe.invalid":
                return b"was_execute failed: app not found\n"
            return b"was_execute ok\n"
        if command == "0 rmfile":
            return b""
        if command.startswith("0 debug"):
            return b"debug failed: app not found\n"
        return b""  # unknown verb: empty reply, like real sdbd

    def _capability_handler(self, conn, remote, local, channels):
        body = f"sdk_version:8.0\nplatform_version:{self.tizen_version}\n".encode()
        payload = format(len(body), "02x").encode() + body
        self._reply_and_close(conn, remote, local, payload, channels)
        channels.pop(local, None)

    def _sync_handler(self, conn, remote, local, channels):
        current_path = None
        buf = bytearray()
        while True:
            cmd, a0, a1, payload = _read_frame(conn)
            if cmd == frames.CMD_CLSE:
                if a0 == local:
                    _send_frame(conn, frames.CMD_CLSE, remote, local)
                    channels.pop(local, None)
                    return
                if a0 in channels:  # stray close for another channel
                    _send_frame(conn, frames.CMD_CLSE, channels[a0], a0)
                    del channels[a0]
                continue
            assert cmd == frames.CMD_WRTE and a0 == local
            _send_frame(conn, frames.CMD_OKAY, remote, local)
            buf += payload
            while len(buf) >= 8:
                ident = bytes(buf[:4])
                length = struct.unpack("<I", bytes(buf[4:8]))[0]
                if len(buf) < 8 + length:
                    break
                data = bytes(buf[8 : 8 + length])
                del buf[: 8 + length]
                if ident == b"SEND":
                    current_path = data.decode().rsplit(",", 1)[0]
                    self.pushed[current_path] = b""
                elif ident == b"DATA":
                    self.pushed[current_path] += data
                elif ident == b"DONE":
                    if any(current_path.startswith(p) for p in self.fail_push_prefixes):
                        out = b"FAIL" + len(b"You cannot push files to this path").to_bytes(4, "little") + b"You cannot push files to this path"
                    else:
                        out = b"OKAY" + (0).to_bytes(4, "little")
                    _send_frame(conn, frames.CMD_WRTE, remote, local, out)
                    self._expect_okay(conn, remote, local, channels)
