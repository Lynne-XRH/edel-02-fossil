"""Independent, deliberately small implementation of the ASCII instructions.

Only the standard library, no edel_fossil imports or field tables. The lab uses
syndromes, this file solves the printed Berlekamp-Welch equations directly.
Run: python3 reference_decoder.py INPUT.fossil OUTPUT
"""
import sys
from hashlib import sha256
from pathlib import Path


def require(ok):
    if not ok:
        raise ValueError("unverifiable capsule")


def product(a, b):
    total = 0
    while b:
        if b & 1:
            total ^= a
        b >>= 1
        a <<= 1
        if a & 256:
            a ^= 0x11D
    return total


times = [bytes(product(a, b) for b in range(256)) for a in range(256)]


def powers(x, count):
    seq = [1]
    for _ in range(1, count):
        seq.append(times[x][seq[-1]])
    return bytes(seq)


points = powers(2, 255)
basis = [powers(x, 191) for x in points]


def solve(rows, n):
    """Triangular elimination on byte rows, then back substitution."""
    pivots = []
    for col in range(n):
        row = len(pivots)
        chosen = next((i for i in range(row, len(rows)) if rows[i][col]), None)
        if chosen is None:
            continue
        rows[row], rows[chosen] = rows[chosen], rows[row]
        inverse = times[rows[row][col]].index(1)
        pivot = rows[row] = rows[row].translate(times[inverse])
        for i in range(row + 1, len(rows)):
            if rows[i][col]:
                add = pivot.translate(times[rows[i][col]])
                rows[i] = (int.from_bytes(rows[i], "big") ^
                           int.from_bytes(add, "big")).to_bytes(n + 1, "big")
        pivots.append(col)
    require(all(not any(r) for r in rows[len(pivots):]))
    answer = bytearray(n)
    for row, col in reversed(list(zip(rows, pivots))):
        value = row[-1]
        for i in range(col + 1, n):
            value ^= times[row[i]][answer[i]]
        answer[col] = value
    return answer


def block(samples):
    require(len(samples) >= 127)
    t = (len(samples) - 127) // 2
    rows = [basis[j][:127 + t] + basis[j][:t + 1].translate(times[y])
            for j, y in samples]
    result = solve(rows, 127 + 2 * t)
    q, w = result[:127 + t], result[127 + t:] + b"\x01"
    f = bytearray(127)
    for d in range(126, -1, -1):
        f[d] = q[d + t]
        for k in range(t + 1):
            q[d + k] ^= times[w[k]][f[d]]
    require(not any(q))
    bad = 0
    for j, y in samples:
        a = 0
        for c in reversed(f):
            a = times[points[j]][a] ^ c
        bad += a != y
    require(bad <= t)
    return f


def recover(wire):
    possible = [(2 * s * s, s, m) for s in range(2, 19)
                for m in (0, (510 * s * s + 7) // 8)
                if len(wire) == 9216 + 510 * s * s + m]
    require(len(possible) == 1)
    B, s, mask_len = possible[0]
    middle = 3072 + 128 * B
    copies = [wire[:3072], wire[middle:middle + 3072], wire[-3072:]]
    valid = {h for h in copies if h[-65:] == sha256(h[:3007]).hexdigest().encode() + b"\n"}
    require(len(valid) == 1)
    fields = valid.pop().decode("ascii").splitlines()
    require(len(fields) >= 5 and fields[0] == "EDEL-02-FOSSIL/0.1")
    meta = dict(line.split("=", 1) for line in fields[1:5])
    size = int(meta["size"])
    require(int(meta["s"]) == s and 0 <= size <= B * 111)
    D = wire[3072:middle] + wire[middle + 3072:6144 + 255 * B]
    M = wire[6144 + 255 * B:-3072]
    require(meta["map"] == (sha256(M).hexdigest() if mask_len else "-"))
    if M and len(D) % 8:
        require(M[-1] % (1 << (8 - len(D) % 8)) == 0)
    data = bytearray()
    for b in range(B):
        pairs = [(i // B, D[i]) for i in range(b, len(D), B)
                 if not M or not M[i // 8] & (128 >> (i % 8))]
        f = block(pairs)
        tag = sha256(b.to_bytes(4, "big") + f[:111]).digest()[:16]
        require(f[111:] == tag)
        data += f[:111]
    require(not any(data[size:]))
    require(sha256(data[:size]).hexdigest() == meta["sha256"])
    return bytes(data[:size])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python3 reference_decoder.py INPUT.fossil OUTPUT")
    try:
        with Path(sys.argv[1]).open("rb") as f:
            data = recover(f.read(195112))
        with Path(sys.argv[2]).open("xb") as f:
            f.write(data)
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"REFUSED: {exc}")
