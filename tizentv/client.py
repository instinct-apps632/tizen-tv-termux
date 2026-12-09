"""SDB client: connection, AUTH handshake, channels, shell, sync push.

Modeled on the reference standalone Tizen SDB client
(PatrickSt1991/tizen-sdb). Key behaviors reproduced deliberately:

- Samsung sdbd sometimes resets a fresh connection mid-handshake,
  especially right after a previous connection was torn down. The whole
  handshake is therefore retried on a fresh socket (3 attempts, short
  delay) before giving up.
- The CNXN banner is exactly b"host::sdb-net-client" with no NUL.
- Secure sdbd builds answer CNXN with an AUTH TOKEN challenge: sign it
  (RSA/SHA-1); if the key is unknown the device challenges again and we
  send the public key.

Only one channel is active at a time; every operation is sequential, so
a simple inline frame pump is enough.
"""

import os
import socket
import time

from . import frames
from .rsakey import load_or_create_key

DEFAULT_PORT = 26101
DEFAULT_KEY_PATH = os.path.expanduser(os.path.join("~", ".tizen-tv-tool", "adbkey.json"))


class SdbError(Exception):
    """Base error for all SDB failures."""


class SdbConnectError(SdbError):
    """TCP connect or CNXN/AUTH handshake failed.

    `stage` is one of: tcp, handshake, auth. `detail` is the raw error.
    """

    def __init__(self, stage: str, detail: str):
        super().__init__(f"{stage}: {detail}")
        self.stage = stage
        self.detail = detail


class SdbAuthError(SdbConnectError):
    def __init__(self, detail: str):
        super().__init__("auth", detail)


class SdbChannelError(SdbError):
    """A service channel failed (device closed it, bad reply)."""


class SdbSyncError(SdbError):
    """sync: push/pull was refused by the device (FAIL payload)."""


class _Channel:
    """One open service channel. Frames are pumped inline by the client."""

    def __init__(self, client: "SdbClient", local_id: int):
        self.client = client
        self.local_id = local_id
        self.remote_id = 0
        self.pending_open = False
        self.inbuf = bytearray()
        self.okays = 0
        self.closed = False

    # -- called by SdbClient._pump ---
    def _on_okay(self):
        self.okays += 1

    def _on_wrte(self, remote_id: int, payload: bytes):
        self.inbuf += payload
        self.client._send(frames.CMD_OKAY, self.local_id, remote_id)

    def _on_clse(self, remote_id: int):
        self.closed = True
        self.client._send(frames.CMD_CLSE, self.local_id, remote_id)

    # -- public API ---
    def write(self, data: bytes):
        view = memoryview(data)
        sent = 0
        while sent < len(view):
            chunk = view[sent : sent + self.client.max_data]
            self.client._send(frames.CMD_WRTE, self.local_id, self.remote_id, bytes(chunk))
            sent += len(chunk)
            while self.okays == 0:
                self.client._pump()
            self.okays -= 1

    def read_exact(self, n: int) -> bytes:
        while len(self.inbuf) < n:
            if self.closed:
                raise EOFError("channel closed mid-read")
            self.client._pump()
        out = bytes(self.inbuf[:n])
        del self.inbuf[:n]
        return out

    def read_all(self) -> bytes:
        while not self.closed:
            self.client._pump()
        out = bytes(self.inbuf)
        self.inbuf.clear()
        return out

    def close(self):
        if not self.closed:
            try:
                self.client._send(frames.CMD_CLSE, self.local_id, self.remote_id)
            except OSError:
                pass
            self.closed = True
        if self.client._channel is self:
            self.client._channel = None


class SdbClient:
    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        timeout: float = 10.0,
        attempts: int = 3,
        attempt_delay: float = 0.4,
        key_path: str = DEFAULT_KEY_PATH,
        key_loader=load_or_create_key,
    ):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.attempts = attempts
        self.attempt_delay = attempt_delay
        self.key_path = key_path
        self._key_loader = key_loader
        self.max_data = frames.DEFAULT_MAX_DATA
        self.device_id = f"{host}:{port}"
        self._sock = None
        self._channel = None
        self._next_id = 0

    # ------------------------------------------------------------------
    # connection
    # ------------------------------------------------------------------

    def connect(self):
        last_error = None
        last_stage = "handshake"
        for attempt in range(self.attempts):
            try:
                self._connect_once()
                return
            except SdbConnectError:
                raise  # tcp-refused and auth failures are not retried
            except (ConnectionError, socket.timeout, EOFError, OSError, frames.FrameError) as exc:
                # includes the known mid-handshake sdbd reset: retry on a fresh socket
                last_error = exc
                self._cleanup()
                if attempt + 1 < self.attempts:
                    time.sleep(self.attempt_delay)
        raise SdbConnectError(last_stage, repr(last_error))

    def _connect_once(self):
        try:
            self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except (ConnectionRefusedError, socket.gaierror) as exc:
            # nothing listening / no such host: retrying will not help
            raise SdbConnectError("tcp", repr(exc)) from exc
        # a reset here is the known mid-handshake sdbd drop: retried by connect()
        self._sock.settimeout(self.timeout)
        self._send(frames.CMD_CNXN, frames.A_VERSION, self.max_data, frames.BANNER)
        key = None
        sent_signature = False
        sent_pubkey = False
        while True:
            command, arg0, _arg1, payload = frames.read_frame(self._sock)
            if command == frames.CMD_CNXN:
                if _arg1:
                    self.max_data = min(self.max_data, _arg1)
                if payload:
                    self.device_id = payload.decode("utf-8", "replace")
                return
            if command != frames.CMD_AUTH:
                raise SdbConnectError("handshake", f"unexpected frame {command:#010x}")
            if arg0 != frames.AUTH_TOKEN:
                raise SdbAuthError(f"unknown auth type {arg0}")
            if not sent_signature:
                key = self._key_loader(self.key_path)
                self._send(frames.CMD_AUTH, frames.AUTH_SIGNATURE, 0, key.sign_sha1(payload))
                sent_signature = True
            elif not sent_pubkey:
                self._send(frames.CMD_AUTH, frames.AUTH_PUBLICKEY, 0, key.adb_public_key())
                sent_pubkey = True
            else:
                raise SdbAuthError("device rejected the signature and the public key")

    def close(self):
        if self._channel is not None:
            self._channel.close()
        self._cleanup()

    def _cleanup(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------
    # frame pump (single active channel)
    # ------------------------------------------------------------------

    def _send(self, command: int, arg0: int, arg1: int, payload: bytes = b""):
        self._sock.sendall(frames.encode_frame(command, arg0, arg1, payload))

    def _pump(self):
        """Read one frame and dispatch it to the active channel."""
        command, arg0, arg1, payload = frames.read_frame(self._sock)
        ch = self._channel
        if command == frames.CMD_OKAY and ch is not None and arg1 == ch.local_id:
            if ch.pending_open and ch.remote_id == 0:
                ch.remote_id = arg0
                ch.pending_open = False
            else:
                ch._on_okay()
        elif command == frames.CMD_WRTE and ch is not None and arg1 == ch.local_id:
            ch._on_wrte(arg0, payload)
        elif command == frames.CMD_CLSE and ch is not None and arg1 == ch.local_id:
            ch._on_clse(arg0)
        elif command in (frames.CMD_WRTE, frames.CMD_CLSE, frames.CMD_OPEN):
            # frame for a channel we do not own: tell the device to close it
            self._send(frames.CMD_CLSE, arg1, arg0)
        # CNXN duplicates are ignored

    def open_channel(self, service: bytes) -> _Channel:
        if self._channel is not None:
            raise SdbChannelError("a channel is already open")
        self._next_id += 1
        local_id = self._next_id
        ch = _Channel(self, local_id)
        ch.pending_open = True
        self._channel = ch
        self._send(frames.CMD_OPEN, local_id, 0, service)
        try:
            while ch.remote_id == 0:
                if ch.closed:
                    raise SdbChannelError(f"device refused service {service!r}")
                self._pump()
        except Exception:
            self._channel = None
            raise
        return ch

    # ------------------------------------------------------------------
    # services
    # ------------------------------------------------------------------

    def shell(self, command: str) -> bytes:
        """Run one sdbd shell verb; returns the raw reply bytes."""
        ch = self.open_channel(b"shell:" + command.encode() + b"\x00")
        try:
            return ch.read_all()
        finally:
            ch.close()

    def shell_text(self, command: str) -> str:
        return self.shell(command).decode("utf-8", "replace")

    def capability(self) -> dict:
        ch = self.open_channel(b"capability:\x00")
        try:
            data = ch.read_all()
        finally:
            ch.close()
        # first two bytes are the payload length in hex
        text = data[2:].decode("utf-8", "replace") if len(data) >= 2 else ""
        result = {}
        for line in text.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                if key and value:
                    result[key.strip()] = value.strip()
        return result

    # -- sync protocol (file transfer) --

    def _sync_write_packet(self, ch: _Channel, ident: bytes, payload: bytes):
        ch.write(ident + len(payload).to_bytes(4, "little") + payload)

    def _sync_read_response(self, ch: _Channel):
        header = ch.read_exact(8)
        ident = header[:4]
        length = int.from_bytes(header[4:], "little")
        payload = ch.read_exact(length) if length else b""
        return ident, payload

    def push(self, local_path: str, remote_path: str, mode: int = 0o100644, progress=None, attempts: int = 3):
        """Push a local file to the device via the sync service.

        Samsung sdbd sometimes stalls mid-transfer on larger files (slow
        flash writes, Wi-Fi hiccups): an OKAY for a WRTE simply never
        arrives and the read times out. Each attempt therefore gets a
        generous per-frame timeout, and a timed-out attempt is retried
        from scratch on a fresh connection. SEND overwrites the remote
        path, so retrying is safe.
        """
        total = os.path.getsize(local_path)
        last_error = None
        for attempt in range(attempts):
            if attempt:
                time.sleep(1.0)
                self.close()
                self.connect()
            sent = 0
            chunks = 0
            try:
                if self._sock is not None:
                    self._sock.settimeout(max(self.timeout, 45.0))
                ch = self.open_channel(b"sync:\x00")
                try:
                    self._sync_write_packet(ch, b"SEND", f"{remote_path},{mode}".encode())
                    with open(local_path, "rb") as fh:
                        while True:
                            chunk = fh.read(frames.SYNC_MAX_DATA)
                            if not chunk:
                                break
                            self._sync_write_packet(ch, b"DATA", chunk)
                            sent += len(chunk)
                            chunks += 1
                            if progress:
                                progress(sent, total)
                    mtime = int(os.path.getmtime(local_path)) & 0xFFFFFFFF
                    self._sync_write_packet(ch, b"DONE", mtime.to_bytes(4, "little"))
                    while True:
                        ident, payload = self._sync_read_response(ch)
                        if ident == b"OKAY":
                            return
                        if ident == b"FAIL":
                            raise SdbSyncError(payload.decode("utf-8", "replace") or "unknown sync failure")
                finally:
                    ch.close()
            except (TimeoutError, socket.timeout) as exc:
                last_error = TimeoutError(
                    f"stall at {sent}/{total} bytes, chunk {chunks + 1}, attempt {attempt + 1}/{attempts}: {exc}"
                )
        raise last_error

    def pull(self, remote_path: str, local_path: str):
        ch = self.open_channel(b"sync:\x00")
        try:
            self._sync_write_packet(ch, b"RECV", remote_path.encode())
            with open(local_path, "wb") as fh:
                while True:
                    ident, payload = self._sync_read_response(ch)
                    if ident == b"DATA":
                        fh.write(payload)
                    elif ident == b"DONE":
                        return
                    elif ident == b"FAIL":
                        raise SdbSyncError(payload.decode("utf-8", "replace") or "unknown sync failure")
        finally:
            ch.close()
