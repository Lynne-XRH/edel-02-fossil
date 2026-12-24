"""The physical grid, damage model and printable representation."""
from dataclasses import replace
from html import escape
from math import isqrt
from random import SystemRandom

from .capsule import MANUAL, encode, restore
from .rs import N, PARITY


def wire_index(s, col, row):
    """Physical byte cell (4 by 2 bits) -> interleaved data index."""
    x, u = divmod(col, s)
    y, v = divmod(row, 2 * s)
    return (15 * y + x) * (2 * s * s) + v * s + u


def corner(s, count):
    """Near-square contiguous top left corner, partial final row if needed."""
    width = max(1, min(15 * s, max(isqrt(count // 2), (count + 34 * s - 1) // (34 * s))))
    if not 0 <= count <= 510 * s**2:
        raise ValueError("corner_size")
    return {wire_index(s, i % width, i // width) for i in range(count)}


def damage(cap, kind, cells=(), rng=None):
    body, holes = bytearray(cap.body), set(cap.holes)
    if kind == "rot":
        # A scenario, not an empirical lifetime prediction. No error positions
        # are supplied to the decoder. Each selected byte loses one bit.
        rng = rng or SystemRandom()
        for b in range(cap.blocks):
            choices = [i for i in range(b, len(body), cap.blocks) if i not in holes]
            for i in rng.sample(choices, min(16, len(choices))):
                body[i] ^= 1 << rng.randrange(8)
    else:
        if kind in ("corner", "excess"):
            count = len(body) * (1 if kind == "corner" else 3) // 5
            marks = corner(cap.s, count)
        elif kind == "brush":
            if not isinstance(cells, list) or len(cells) > len(body):
                raise ValueError("brush_cells")
            if any(type(i) is not int or not 0 <= i < len(body) for i in cells):
                raise ValueError("brush_cells")
            cols = 15 * cap.s
            marks = {wire_index(cap.s, i % cols, i // cols) for i in cells}
        else:
            raise ValueError("damage_kind")
        for i in marks:
            body[i] = 255
        holes.update(marks)
    return replace(cap, body=bytes(body), holes=frozenset(holes), intact=(0, 1, 2))


def metrics(cap, baseline=None):
    """The baseline is for display ONLY. Imported data has unknown errors."""
    v, u = [0] * cap.blocks, [0] * cap.blocks
    for i in cap.holes:
        v[i % cap.blocks] += 1
    if baseline is not None:
        if len(baseline) != len(cap.body):
            raise ValueError("baseline_length")
        for i, (a, b) in enumerate(zip(cap.body, baseline)):
            if a != b and i not in cap.holes:
                u[i % cap.blocks] += 1
    return summarize(v, u, baseline is not None)


def summarize(v, u, known=True):
    costs = [a + 2 * b for a, b in zip(v, u)]
    worst = max(costs)
    return {"erased": sum(v), "errors": sum(u) if known else None,
            "damaged": sum(v) + sum(u), "total": len(v) * N,
            "worst": worst, "block": costs.index(worst),
            "budget": PARITY, "margin": PARITY - worst,
            "over": [i for i, c in enumerate(costs) if c > PARITY]}


def bit_rows(cap):
    """Rows of 0/1 bytes. A big-endian nibble lies on each half of a cell."""
    s = cap.s
    for y in range(34 * s):
        row = [cap.body[wire_index(s, x, y)] for x in range(15 * s)]
        for shift in (4, 0):
            yield "".join(f"{(v >> shift) & 15:04b}" for v in row)


def _runs(bits):
    start = None
    for i, c in enumerate(bits + "0"):
        if c == "1" and start is None:
            start = i
        elif c == "0" and start is not None:
            yield start, i - start
            start = None


def printable(cap):
    """Rebuild a verified, undamaged print. No fonts, URLs or JS are loaded."""
    clean = encode(restore(cap).data)
    h = clean.bootstrap.decode("ascii")
    s = clean.s
    scale = max(420, 24 * s * 2)
    # Landscape ISO proportions. At natural size modules are at least 0.38 mm.
    width = 568
    height = width * 68 / 60
    x0, y0 = 40, 108
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{scale}mm" '
        f'height="{scale * 848 / 1200:.2f}mm" viewBox="0 0 1200 848">',
        '<title>edel-02-fossil / v0.1 / printable recovery sheet</title>',
        '<metadata>' + escape(h * 3) + '</metadata>',
        '<rect width="1200" height="848" fill="white"/>',
        '<g font-family="monospace" fill="black">',
        '<text x="30" y="40" font-size="22" font-weight="bold">EDEL LAB  /  02    FOSSIL CAPSULE</text>',
        f'<text x="30" y="65" font-size="13">v0.1    RS(255,127)    {60*s} x {68*s} bits'
        f'    {clean.size} bytes    black=1</text>',
        '<path d="M30 79H1170" stroke="black"/>',
        f'<svg id="matrix" x="{x0}" y="{y0}" width="{width}" height="{height:.5f}" '
        f'viewBox="0 0 {60*s} {68*s}" shape-rendering="crispEdges">',
    ]
    for y, bits in enumerate(bit_rows(clean)):
        line = "".join(f"M{x} {y}h{length}v1H{x}Z" for x, length in _runs(bits))
        out.append(f'<path d="{line}"/>')
    out.append('</svg>')
    for x, dx in ((x0 - 10, 14), (x0 + width + 10, -14)):
        for y, dy in ((y0 - 10, 14), (y0 + height + 10, -14)):
            out.append(f'<path d="M{x+dx} {y}h{-dx}v{dy}" fill="none" stroke="black" stroke-width="2"/>')
    lines = h.splitlines()[:5] + [""] + MANUAL.splitlines()
    step = min(14, 685 / len(lines))
    for j, line in enumerate(lines):
        out.append(f'<text x="648" y="{106 + j * step:.2f}" font-size="11.2">{escape(line)}</text>')
    out.extend((
        '<text x="30" y="792" font-size="11">PAYLOAD SHA256</text>',
        f'<text x="30" y="812" font-size="13">{clean.checksum}</text>',
        '<text x="648" y="812" font-size="11">Use the five printed fields directly for paper recovery.</text>',
        '</g></svg>'))
    return "\n".join(out).encode("ascii")
