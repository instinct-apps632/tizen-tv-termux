"""SDB wire-protocol framing.

SDB (Smart Development Bridge) is derived from ADB: every message is a
24-byte little-endian header followed by an optional payload:

    uint32 command
    uint32 arg0
    uint32 arg1
    uint32 data_length
    uint32 data_checksum   (sum of payload bytes)
    uint32 magic           (command ^ 0xffffffff)

Protocol constants and handshake behavior are modeled on the reference
implementation of a working standalone Tizen SDB client
(PatrickSt1991/tizen-sdb, TizenSdb.Core/SdbClient).
"""

import struct

CMD_CNXN = 0x4E584E43  # 'CNXN'
CMD_AUTH = 0x48545541  # 'AUTH'
CMD_OPEN = 0x4E45504F  # 'OPEN'
CMD_OKAY = 0x59414B4F  # 'OKAY'
CMD_WRTE = 0x45545257  # 'WRTE'
CMD_CLSE = 0x45534C43  # 'CLSE'

COMMAND_NAMES = {
    CMD_CNXN: "CNXN",
    CMD_AUTH: "AUTH",
    CMD_OPEN: "OPEN",
    CMD_OKAY: "OKAY",
    CMD_WRTE: "WRTE",
    CMD_CLSE: "CLSE",
}

A_VERSION = 0x01000000
DEFAULT_MAX_DATA = 4096
SYNC_MAX_DATA = 64 * 1024

AUTH_TOKEN = 1
AUTH_SIGNATURE = 2
AUTH_PUBLICKEY = 3

# The exact banner a working SDB client sends. No trailing NUL.
BANNER = b"host::sdb-net-client"

HEADER_LEN = 24
_HEADER = struct.Struct("<6I")


class FrameError(Exception):
    """Malformed frame received from the device."""


def checksum(payload: bytes) -> int:
    return sum(payload) & 0xFFFFFFFF


def encode_frame(command: int, arg0: int, arg1: int, payload: bytes = b"") -> bytes:
    return (
        _HEADER.pack(
            command,
            arg0,
            arg1,
            len(payload),
            checksum(payload),
            command ^ 0xFFFFFFFF,
        )
        + payload
    )


def decode_header(header: bytes):
    """Return (command, arg0, arg1, payload_length) after validating the header."""
    if len(header) != HEADER_LEN:
        raise FrameError(f"header must be {HEADER_LEN} bytes, got {len(header)}")
    command, arg0, arg1, data_length, data_checksum, magic = _HEADER.unpack(header)
    if magic != (command ^ 0xFFFFFFFF):
        raise FrameError(f"bad magic for command {COMMAND_NAMES.get(command, hex(command))}")
    return command, arg0, arg1, data_length, data_checksum


def recv_exact(sock, n: int) -> bytes:
    """Read exactly n bytes or raise EOFError/timeout."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("device closed the connection")
        buf += chunk
    return bytes(buf)


def read_frame(sock):
    """Read one full frame. Returns (command, arg0, arg1, payload)."""
    command, arg0, arg1, data_length, data_checksum = decode_header(recv_exact(sock, HEADER_LEN))
    payload = recv_exact(sock, data_length) if data_length else b""
    if checksum(payload) != data_checksum:
        raise FrameError("payload checksum mismatch")
    return command, arg0, arg1, payload
