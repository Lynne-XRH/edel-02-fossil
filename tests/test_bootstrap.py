"""Interoperability without importing the production decoder in the reader."""
import random
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import reference_decoder
from edel_fossil.capsule import HEADER, encode
from edel_fossil.matrix import damage, printable


def test_standalone_bootstrap_from_surviving_middle_header(tmp_path):
    # Copy just the reader and a damaged file to an isolated location.
    expected = ("没有原软件也要读得懂。\n" * 17).encode()
    cap = damage(damage(encode(expected), "corner"), "rot", rng=random.Random(27))
    wire = b"!" * HEADER + cap.pack()[HEADER:-HEADER] + b"?" * HEADER
    (tmp_path / "reader.py").write_bytes(Path(reference_decoder.__file__).read_bytes())
    (tmp_path / "lost.fossil").write_bytes(wire)
    subprocess.run([sys.executable, "-I", "-S", "reader.py", "lost.fossil", "found"],
                   cwd=tmp_path, check=True)
    assert (tmp_path / "found").read_bytes() == expected


def test_reader_fails_closed():
    cap = damage(encode(b"never output this"), "excess")
    with pytest.raises(ValueError):
        reference_decoder.recover(cap.pack())


def test_reconstruct_from_visible_svg_paths_only():
    raw = "一百年后。\n".encode()
    cap = encode(raw)
    svg = printable(damage(cap, "corner"))
    assert b"<script" not in svg and b"href=" not in svg
    root = ET.fromstring(svg)
    # Recover D from visible black runs. No use of <metadata> or bit_rows.
    matrix = root.find(".//*[@id='matrix']")
    width, height = map(int, matrix.get("viewBox").split()[2:])
    assert (width, height) == (120, 136)
    grid = [bytearray(width) for _ in range(height)]
    for path in matrix:
        for x, y, n, left in re.findall(r"M(\d+) (\d+)h(\d+)v1H(\d+)Z", path.get("d")):
            assert x == left
            grid[int(y)][int(x):int(x) + int(n)] = bytes([1]) * int(n)
    s = width // 60
    reconstructed = bytearray()
    for ty in range(17):
        for tx in range(15):
            for b in range(2 * s * s):
                x = 4 * (tx * s + b % s)
                y = 2 * (ty * 2 * s + b // s)
                bits = grid[y][x:x + 4] + grid[y + 1][x:x + 4]
                reconstructed.append(sum(c << (7 - i) for i, c in enumerate(bits)))
    assert reconstructed == cap.body
    visible = [el.text for el in root.iter("{http://www.w3.org/2000/svg}text")]
    assert cap.checksum in visible
    assert all(line in visible for line in cap.bootstrap.decode().splitlines()[:5])
    assert any("Gaussian elimination" in line for line in visible if line)
    # The printed samples alone, plus the human-readable checksum, recover bytes.
    out = bytearray()
    for b in range(2 * s * s):
        f = reference_decoder.block(list(enumerate(reconstructed[b::2 * s * s])))
        tag = reference_decoder.sha256(b.to_bytes(4, "big") + f[:111]).digest()
        assert f[111:] == tag[:16]
        out.extend(f[:111])
    assert not any(out[len(raw):]) and bytes(out[:len(raw)]) == raw
    assert reference_decoder.sha256(out[:len(raw)]).hexdigest() in visible
