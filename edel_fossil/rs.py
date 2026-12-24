"""Evaluation RS(255,127) over GF(2^8). All polynomials are low degree first.

An error is one wrong field element, regardless of how many bits differ.
Callers MUST validate the recovered payload independently of the RS checks.
"""
from functools import reduce
from operator import xor

N, K = 255, 127
PARITY = N - K


class Uncorrectable(ValueError):
    """The received word cannot be certified within the decoding radius."""


def _tables():
    exp = [1]
    for _ in range(1, N):
        v = exp[-1] << 1
        exp.append(v ^ 0x11D if v & 256 else v)
    log = [0] * 256
    for i, x in enumerate(exp):
        log[x] = i
    exp *= 2
    mul = tuple(bytes(exp[log[x] + log[y]] if x and y else 0
                      for y in range(256)) for x in range(256))
    return exp, log, mul


EXP, LOG, MUL = _tables()


def _div(x, y):
    if not y:
        raise Uncorrectable("singular_locator")
    return EXP[LOG[x] + N - LOG[y]] if x else 0


def evaluate(poly, point):
    times = MUL[point]
    value = 0
    for c in reversed(poly):
        value = times[value] ^ c
    return value


def _basis(terms, exponents):
    return tuple(bytes(EXP[i * j % N] for j in exponents) for i in range(terms))


FORWARD = _basis(K, range(N))
CHECK = _basis(N, range(1, PARITY + 1))
INVERSE = _basis(N, range(0, -K, -1))


def _transform(poly, basis):
    """Evaluate a polynomial at all the basis points at once.

    translate multiplies an entire row of field elements. Packing the row
    as an unsigned integer performs parallel byte XOR, with no carries.
    """
    total = 0
    for c, row in zip(poly, basis):
        if c:
            total ^= int.from_bytes(row.translate(MUL[c]), "big")
    return total.to_bytes(len(basis[0]), "big")


def encode_word(coeffs):
    if len(coeffs) != K:
        raise ValueError("wrong coefficient count")
    return _transform(coeffs, FORWARD)


def _locator(series):
    """Berlekamp–Massey for a syndrome sequence with erasures removed."""
    c = [1]
    b = [1]
    degree, shift, last = 0, 1, 1
    for i, s in enumerate(series):
        delta = s
        for j in range(1, degree + 1):
            delta ^= MUL[c[j]][series[i - j]]
        if not delta:
            shift += 1
            continue
        previous = c.copy()
        scale = MUL[_div(delta, last)]
        c.extend([0] * (len(b) + shift - len(c)))
        for j, v in enumerate(b):
            c[j + shift] ^= scale[v]
        if 2 * degree <= i:
            degree, b, last, shift = i + 1 - degree, previous, delta, 1
        else:
            shift += 1
    if 2 * degree > len(series):
        raise Uncorrectable("error_budget")
    return c[:degree + 1]


def _correct(received, erased, syndrome):
    # S[r+1] + x*S[r] cancels the contribution at x for every r.
    series = syndrome
    for j in erased:
        times = MUL[EXP[j]]
        series = [a ^ times[b] for a, b in zip(series[1:], series)]
    locator = _locator(series)
    errors = [j for j in range(N)
              if evaluate(locator, EXP[N - j]) == 0] if len(locator) > 1 else []
    if len(errors) != len(locator) - 1 or erased.intersection(errors):
        raise Uncorrectable("locator_roots")

    positions = sorted(erased) + errors
    if 2 * len(errors) + len(erased) > PARITY or not positions:
        raise Uncorrectable("error_budget")
    # Add known roots to the error locator. Omega = Lambda*S mod z^t.
    for j in erased:
        times = MUL[EXP[j]]
        locator.append(0)
        for d in range(len(locator) - 1, 0, -1):
            locator[d] ^= times[locator[d - 1]]
    omega = [reduce(xor, (MUL[locator[d]][syndrome[i - d]]
                          for d in range(i + 1)), 0)
             for i in range(len(positions))]
    derivative = [v if d % 2 else 0 for d, v in enumerate(locator)][1:]
    fixed = bytearray(received)
    for j in positions:
        z = EXP[N - j]
        fixed[j] ^= _div(evaluate(omega, z), evaluate(derivative, z))
    return bytes(fixed), len(errors)


def decode_word(received, erasures=()):
    """Return 127 coefficients and the number of repaired unmarked symbols."""
    erased = set(erasures)
    if len(received) != N or any(not 0 <= j < N for j in erased):
        raise Uncorrectable("word_geometry")
    if len(erased) > PARITY:
        raise Uncorrectable("erasure_budget")
    syndrome = _transform(received, CHECK)
    fixed, count = received, 0
    if any(syndrome):
        fixed, count = _correct(received, erased, syndrome)
    # Inverse DFT: 1/255 == 1 in characteristic two.
    coeffs = _transform(fixed, INVERSE)
    if encode_word(coeffs) != fixed:
        raise Uncorrectable("word_check")
    return coeffs, count
