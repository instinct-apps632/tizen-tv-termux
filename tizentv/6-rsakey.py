"""Pure-Python RSA for the SDB AUTH handshake.

Zero dependencies so the tool runs in a stock Termux Python with no pip
installs. Implements:

- RSA key generation (Miller-Rabin), saved once and reused.
- RSASSA-PKCS1-v1_5 with SHA-1 (what ADB/SDB AUTH_SIGNATURE uses).
- The Android RSAPublicKey blob format (what AUTH_PUBLICKEY sends):
  uint32 modulus_size_words, uint32 n0inv, modulus (little-endian),
  rr = R^2 mod n (little-endian), uint32 exponent.
"""

import base64
import hashlib
import json
import os
import secrets
import struct

# SHA-1 DigestInfo prefix: 3021300906052b0e03021a05000414
_SHA1_DER_PREFIX = bytes.fromhex("3021300906052b0e03021a05000414")

_SMALL_PRIMES = [
    3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67,
    71, 73, 79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131, 137, 139,
    149, 151, 157, 163, 167, 173, 179, 181, 191, 193, 197, 199, 211, 223,
    227, 229, 233, 239, 241, 251, 257, 263, 269, 271, 277, 281, 283, 293,
    307, 311, 313, 317, 331, 337, 347, 349,
]


def _is_probable_prime(n: int, rounds: int = 40) -> bool:
    if n < 2:
        return False
    if n == 2:
        return True
    if n % 2 == 0:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d = n - 1
    r = 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _gen_prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if any(candidate % p == 0 for p in _SMALL_PRIMES):
            continue
        if _is_probable_prime(candidate):
            return candidate


class RsaKey:
    """An RSA private key with the operations SDB auth needs."""

    def __init__(self, n: int, e: int, d: int, p: int, q: int):
        self.n = n
        self.e = e
        self.d = d
        self.p = p
        self.q = q
        self._dp = d % (p - 1)
        self._dq = d % (q - 1)
        self._qinv = pow(q, -1, p)

    @classmethod
    def generate(cls, bits: int = 2048, e: int = 65537) -> "RsaKey":
        while True:
            p = _gen_prime(bits // 2)
            q = _gen_prime(bits - bits // 2)
            if p == q:
                continue
            n = p * q
            if n.bit_length() != bits:
                continue
            phi = (p - 1) * (q - 1)
            if phi % e == 0:
                continue
            d = pow(e, -1, phi)
            return cls(n, e, d, p, q)

    # --- persistence (our own JSON format; not secret-bearing on a TV dev link) ---

    def to_json(self) -> str:
        return json.dumps({k: format(v, "x") for k, v in
                           (("n", self.n), ("e", self.e), ("d", self.d),
                            ("p", self.p), ("q", self.q))})

    @classmethod
    def from_json(cls, text: str) -> "RsaKey":
        data = json.loads(text)
        return cls(*(int(data[k], 16) for k in ("n", "e", "d", "p", "q")))

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(self.to_json())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> "RsaKey":
        with open(path) as fh:
            return cls.from_json(fh.read())

    # --- crypto ---

    def _modexp_crt(self, m: int) -> int:
        m1 = pow(m, self._dp, self.p)
        m2 = pow(m, self._dq, self.q)
        h = (self._qinv * (m1 - m2)) % self.p
        return (m2 + h * self.q) % self.n

    def sign_sha1(self, token: bytes) -> bytes:
        """RSASSA-PKCS1-v1_5 signature over the SHA-1 of token."""
        digest = _SHA1_DER_PREFIX + hashlib.sha1(token).digest()
        k = (self.n.bit_length() + 7) // 8
        ps = b"\xff" * (k - len(digest) - 3)
        em = b"\x00\x01" + ps + b"\x00" + digest
        sig = self._modexp_crt(int.from_bytes(em, "big"))
        return sig.to_bytes(k, "big")

    # --- Android RSAPublicKey blob ---

    def public_blob(self) -> bytes:
        bits = self.n.bit_length()
        size = bits // 8
        words = size // 4
        n0inv = (-pow(self.n, -1, 1 << 32)) % (1 << 32)
        modulus_le = self.n.to_bytes(size, "little")
        rr = pow(pow(2, bits), 2, self.n)  # (2^bits)^2 mod n
        rr_le = rr.to_bytes(size, "little")
        return (
            struct.pack("<II", words, n0inv)
            + modulus_le
            + rr_le
            + struct.pack("<I", self.e)
        )

    def adb_public_key(self, user_info: str = "tizen@phone") -> bytes:
        return base64.b64encode(self.public_blob()) + b" " + user_info.encode() + b"\x00"


def load_or_create_key(path: str, bits: int = 2048) -> RsaKey:
    try:
        return RsaKey.load(path)
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        key = RsaKey.generate(bits)
        key.save(path)
        return key
