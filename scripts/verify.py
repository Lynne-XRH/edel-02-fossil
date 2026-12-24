"""Reproducible v0.1 boundary and rejection measurements, no pytest needed."""
import platform
import random
import time
from collections import Counter
from dataclasses import replace
from math import isqrt

from edel_fossil.capsule import Refused, decode, encode
from edel_fossil.matrix import corner, damage, metrics

SEED = 20261224
TRIALS = 100


def require(condition, name):
    if not condition:
        raise RuntimeError(name)


def corrupt(cap, where, marked):
    data = bytearray(cap.body)
    for i in where:
        data[i] = 255 if marked else data[i] ^ 255
    return replace(cap, body=bytes(data), holes=frozenset(where) if marked else frozenset())


def trial(name, original, candidate, expected):
    stats = metrics(candidate, original.body)
    start = time.perf_counter()
    try:
        recovered = decode(candidate.pack())
    except Refused as exc:
        outcome = "REFUSE"
        require(bool(exc.blocks), "missing block diagnostics")
    else:
        outcome = "OK"
        require(recovered == SOURCE, "silent miscorrection")
    duration = time.perf_counter() - start
    require(outcome == expected, name)
    print(f"{name:25s} {stats['damaged']:4d}/{stats['total']} "
          f"{stats['damaged'] / stats['total'] * 100:7.3f}% "
          f"max_cost={stats['worst']:3d} {outcome:6s} {duration * 1000:7.1f} ms")


def main():
    print(platform.platform(), platform.machine(), "Python", platform.python_version())
    print(f"seed={SEED} bytes={len(SOURCE)}")
    t0 = time.perf_counter()
    cap = encode(SOURCE)
    B = cap.blocks
    n = len(cap.body)
    print(f"encode={(time.perf_counter()-t0)*1000:.1f} ms B={B} wire={len(cap.pack())} sha256={cap.checksum}")
    trial("clean", cap, cap, "OK")
    trial("corner-20", cap, damage(cap, "corner"), "OK")
    trial("corner-25", cap, corrupt(cap, corner(cap.s, n // 4), True), "OK")
    trial("corner-60", cap, damage(cap, "excess"), "REFUSE")
    # The screen corner changes width at certain counts. Search ALL larger
    # counts downwards from the pigeonhole bound instead of assuming monotonicity.
    count = next(k for k in range(128 * B, 0, -1)
                 if max(Counter(i % B for i in corner(cap.s, k)).values()) <= 128)
    w = isqrt(count // 2)
    print(f"corner family: maximum={count}, width={w}, full rows={count//w}, extra cells={count%w}")
    for k in (count, count + 1):
        trial(f"corner-{k}", cap, corrupt(cap, corner(cap.s, k), True),
              "OK" if k == count else "REFUSE")
    for marked, bound in ((True, 128 * B), (False, 64 * B)):
        for k in (bound, bound + 1):
            name = ("marked" if marked else "unknown") + f"-prefix-{k}"
            trial(name, cap, corrupt(cap, range(k), marked), "OK" if k == bound else "REFUSE")
    trial("single-word-129", cap, corrupt(cap, range(0, 129 * B, B), True), "REFUSE")

    rng = random.Random(SEED)
    rejected = passed = silent = 0
    for index in range(TRIALS):
        # Hold one word at the exact mixed boundary, then corrupt one more
        # unknown symbol. Preserve addresses and change every unknown byte.
        v = 2 * rng.randrange(65)
        u = (128 - v) // 2
        b = index % B
        hits = [j * B + b for j in rng.sample(range(255), u + v + 1)]
        damaged = corrupt(cap, hits[:v], True)
        body = bytearray(damaged.body)
        for i in hits[v:-1]:
            body[i] ^= rng.randrange(1, 256)
        passed += decode(replace(damaged, body=bytes(body)).pack()) == SOURCE
        body[hits[-1]] ^= rng.randrange(1, 256)
        try:
            result = decode(replace(damaged, body=bytes(body)).pack())
            silent += result != SOURCE
        except Refused as exc:
            require(any(bad["block"] == b for bad in exc.blocks), "wrong rejection region")
            rejected += 1
    print(f"mixed-boundary={passed}/{TRIALS} over-limit-refused={rejected}/{TRIALS} silent={silent}")
    require(passed == rejected == TRIALS and silent == 0, "mixed test failure")
    print(f"total={time.perf_counter()-t0:.3f} s")


SOURCE = random.Random(SEED).randbytes(888)
if __name__ == "__main__":
    main()
