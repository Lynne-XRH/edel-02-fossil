"""Binary wire format, triplicated bootstrap and all-or-nothing validation."""
from dataclasses import dataclass
from hashlib import sha256
from math import isqrt

from . import rs

HEADER = 3072
CHUNK = 111
MIN_S, MAX_S = 2, 18
MAX_DATA = CHUNK * 2 * MAX_S**2
MAX_FILE = HEADER * 3 + (2 * MAX_S**2 * rs.N * 9 + 7) // 8
MAGIC = "EDEL-02-FOSSIL/0.1"
MANUAL = """BOOTSTRAP / ASCII / all offsets and indices are zero based
Preserve byte positions. LF=10. Decimal numbers. SHA256 hex lowercase.
H is 3072 bytes. Its last 65 bytes are SHA256(first 3007 bytes) in
64 hex chars then LF. The first 5 lines give magic, payload byte
length, s, payload SHA256, and map SHA256 (or '-' for no map).
Use intact H copies only. Require >=1 and all valid copies identical.
Header text through this manual ends in LF. Pad with spaces up to
byte offset 3006 and write LF at 3006 before hashing. SHA256 means
the standard 256-bit SHA-2 hash. All file positions count bytes.

WIRE: H | D[0:128*B] | H | D[128*B:] | M | H
B=2*s*s blocks, 2<=s<=18, len(D)=255*B. If map='-', M is empty;
else M has ceil(len(D)/8) bytes. Check exact file size and map hash.
To find H without metadata try both map lengths and all possible s.
Treat a set bit i (MSB first) in M as missing D[i]. Add any known
holes. D[j*B+b] is sample j of block b. Decode each b separately.
Require 0<=size<=111*B, 0<=b<B. Unused final map bits must be zero.
Original files have no map. An erasure means that sample is ignored
regardless of its current value. Do not shift later samples.

FIELD: GF(256), bytes as binary polynomials, bit i means x^i.
Add/subtract by XOR. Multiply by 2: shift left one, XOR 0x11D if
bit 8 set. General product: XOR shifted/reduced multiples selected
by bits of multiplier. Inverse of nonzero a = a^254 (field power).
RS(255,127): y[j]=f(2^j), j=0..254. f has 127 byte coefficients
in ascending degree order. 2*unknown errors + erasures <= 128.

RECOVER: omit holes, let m be samples left. Fail if m<127.
Set t=floor((m-127)/2). For remaining pairs (x=2^j,y=y[j]) solve
Q(x)=y*W(x) over this field. W is monic of degree t, deg Q<127+t.
These are linear equations in Q coefficients and lower t of W:
sum(q[i]*x^i) + y*sum(w[i]*x^i, i<t) = y*x^t.
Use Gaussian elimination, set free variables to 0. Fail if inconsistent.
Divide Q by W (polynomial long division), require zero remainder.
Pad quotient f to 127 coefficients. Re-evaluate at all known x and
reject if >t mismatches. With no errors, interpolation also works.

BLOCK: first 111 coefficients are data P, last 16 are first 16 raw
bytes of SHA256(uint32_big_endian(b) || P). Verify every tag.
Join P in block order. Require zero padding after payload length,
cut to length, verify payload SHA256. Text is UTF-8. If ANY check
fails release NOTHING. Hashes detect damage, not hostile rewriting.

PRINT: read 60*s by 68*s bits, black=1. Tile j in 15 columns and
17 rows, row-major. Each tile holds s columns by 2*s rows of bytes
in block order. Each byte is 4 by 2 bits, MSB first, row-major.
Mark unreadable bytes as holes. For a clean print M is empty.
"""


class Refused(ValueError):
    """Public failure contains diagnostics only, never partial plaintext."""
    def __init__(self, reason, blocks=()):
        super().__init__(reason)
        self.reason = reason
        self.blocks = list(blocks)


def digest(data):
    return sha256(data).hexdigest()


def header(size, s, checksum, map_hash="-"):
    fields = f"{MAGIC}\nsize={size}\ns={s}\nsha256={checksum}\nmap={map_hash}\n"
    prefix = (fields + MANUAL).encode("ascii")
    if len(prefix) > HEADER - 66:
        raise ValueError("bootstrap too long")
    prefix = prefix.ljust(HEADER - 66, b" ") + b"\n"
    return prefix + digest(prefix).encode("ascii") + b"\n"


def _tag(b, data):
    return sha256(b.to_bytes(4, "big") + data).digest()[:16]


def _geometry(length):
    # No allocation or seeking based on untrusted in-band lengths.
    for s in range(MIN_S, MAX_S + 1):
        count = 2 * s * s * rs.N
        for mask_bytes in (0, (count + 7) // 8):
            if length == 3 * HEADER + count + mask_bytes:
                return s, count, mask_bytes
    raise Refused("file_size")


def mask_bytes(holes, n):
    if not holes:
        return b""
    mask = bytearray((n + 7) // 8)
    for i in holes:
        mask[i // 8] |= 128 >> (i % 8)
    return bytes(mask)


@dataclass(frozen=True)
class Capsule:
    size: int
    s: int
    checksum: str
    body: bytes
    holes: frozenset = frozenset()
    intact: tuple = (0, 1, 2)

    @property
    def blocks(self):
        return 2 * self.s**2

    @property
    def bootstrap(self):
        mask = mask_bytes(self.holes, len(self.body))
        return header(self.size, self.s, self.checksum, digest(mask) if mask else "-")

    def pack(self):
        h = self.bootstrap
        mid = 128 * self.blocks
        mask = mask_bytes(self.holes, len(self.body))
        return b"".join((h, self.body[:mid], h, self.body[mid:], mask, h))


def encode(data):
    if len(data) > MAX_DATA:
        raise ValueError("data_limit")
    s = max(MIN_S, isqrt(max(0, len(data) - 1) // (2 * CHUNK)) + 1)
    blocks = 2 * s**2
    body = bytearray(rs.N * blocks)
    for b in range(blocks):
        chunk = data[b * CHUNK:(b + 1) * CHUNK].ljust(CHUNK, b"\x00")
        body[b::blocks] = rs.encode_word(chunk + _tag(b, chunk))
    return Capsule(len(data), s, digest(data), bytes(body))


def unpack(wire):
    if not isinstance(wire, (bytes, bytearray, memoryview)) or len(wire) > MAX_FILE:
        raise Refused("file_size")
    wire = bytes(wire)
    s, n, map_n = _geometry(len(wire))
    mid = 128 * 2 * s**2
    offsets = (0, HEADER + mid, len(wire) - HEADER)
    valid = {}
    for i, offset in enumerate(offsets):
        h = wire[offset:offset + HEADER]
        if h[-65:] == digest(h[:-65]).encode("ascii") + b"\n":
            valid[i] = h
    if not valid:
        raise Refused("headers_lost")
    if len(set(valid.values())) != 1:
        raise Refused("headers_disagree")
    h = next(iter(valid.values()))
    try:
        lines = h.decode("ascii").splitlines()
        size = int(lines[1].removeprefix("size="))
        checksum = lines[3].removeprefix("sha256=")
        map_hash = lines[4].removeprefix("map=")
        if (not 0 <= size <= 2 * s**2 * CHUNK or len(checksum) != 64
                or any(c not in "0123456789abcdef" for c in checksum)
                or len(map_hash) != (64 if map_n else 1)
                or h != header(size, s, checksum, map_hash)):
            raise Refused("header_fields")
    except (UnicodeError, ValueError, IndexError) as exc:
        raise Refused("header_fields") from exc
    body = wire[HEADER:HEADER + mid] + wire[2 * HEADER + mid:2 * HEADER + n]
    mask = wire[2 * HEADER + n:-HEADER]
    if map_hash != (digest(mask) if map_n else "-"):
        raise Refused("map_hash")
    if map_n and n % 8 and mask[-1] & ((1 << (8 - n % 8)) - 1):
        raise Refused("map_padding")
    holes = frozenset(i for i in range(n) if mask and mask[i // 8] & (128 >> (i % 8)))
    return Capsule(size, s, checksum, body, holes, tuple(valid))


@dataclass(frozen=True)
class Recovery:
    data: bytes
    errors: tuple
    erasures: int


def restore(cap):
    erased = [[] for _ in range(cap.blocks)]
    for i in cap.holes:
        erased[i % cap.blocks].append(i // cap.blocks)
    result = bytearray()
    failed, errors = [], []
    for b in range(cap.blocks):
        try:
            coeff, count = rs.decode_word(cap.body[b::cap.blocks], erased[b])
            part = coeff[:CHUNK]
            if coeff[CHUNK:] != _tag(b, part):
                raise rs.Uncorrectable("block_tag")
            result.extend(part)
            errors.append(count)
        except rs.Uncorrectable as exc:
            start = min(cap.size, b * CHUNK)
            failed.append({"block": b, "reason": str(exc), "start": start,
                           "end": min(cap.size, (b + 1) * CHUNK),
                           "erasures": len(erased[b])})
    if failed:
        raise Refused("blocks_failed", failed)
    if any(result[cap.size:]):
        raise Refused("padding")
    data = bytes(result[:cap.size])
    if len(data) != cap.size or digest(data) != cap.checksum:
        raise Refused("payload_hash")
    return Recovery(data, tuple(errors), len(cap.holes))


def decode(wire):
    return restore(unpack(wire)).data
