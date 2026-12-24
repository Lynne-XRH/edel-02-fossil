import random
from dataclasses import replace
from hashlib import sha256

import pytest

from edel_fossil import rs
from edel_fossil.capsule import (CHUNK, HEADER, MAX_DATA, MAX_FILE, Refused,
                                  decode, digest, encode, restore, unpack)
from edel_fossil.matrix import corner, damage, metrics, wire_index


@pytest.mark.parametrize("data", [b"", b"\x00", b"\xff\xfe\x00\x00", b"X" * 110,
                                  b"X" * 111, b"X" * 112, b"x" * 888, b"x" * 889,
                                  "归档🌐e\u0301\n\r\n中文\u0000漢字".encode(),
                                  bytes(range(256)) * 5])
def test_exact_bytes(data):
    wire = encode(data).pack()
    assert decode(wire) == data
    assert unpack(wire).pack() == wire
    assert unpack(wire).checksum == sha256(data).hexdigest()
    assert len(wire) == 9216 + (2040 if len(data) <= 888 else 4590)


def test_largest_file_and_one_over():
    raw = random.Random(777).randbytes(MAX_DATA)
    cap = encode(raw)
    assert decode(cap.pack()) == raw
    assert len(damage(cap, "corner").pack()) == MAX_FILE
    with pytest.raises(ValueError):
        encode(raw + b"!")


def test_empty_capsule_is_a_real_rs_archive():
    cap = encode(b"")
    assert len(set(cap.body)) > 200
    assert cap.size == 0 and len(cap.body) == 2040
    assert decode(damage(cap, "corner").pack()) == b""


@pytest.mark.parametrize("s", [2, 3, 4, 8, 18])
def test_physical_mapping_is_a_bijection(s):
    cells = {wire_index(s, col, row) for row in range(34 * s) for col in range(15 * s)}
    assert cells == set(range(510 * s * s))


@pytest.mark.parametrize("mode", ["corner", "center", "edge", "unmarked"])
def test_25_percent_contiguous_damage(mode):
    data = random.Random(567).randbytes(840)
    cap = encode(data)
    if mode == "corner":
        marks = corner(cap.s, len(cap.body) // 4)
    elif mode == "center":
        marks = {wire_index(2, x, y) for x in range(7, 22) for y in range(17, 51)}
    elif mode == "edge":
        marks = {wire_index(2, x, y) for x in range(30) for y in range(17)}
    else:
        # No erasure hints. A serialized 25% burst gives 63 or 64 errors per word.
        marks = set(range(1003, 1513))
    assert len(marks) * 4 == len(cap.body)
    body = bytearray(cap.body)
    for i in marks:
        body[i] ^= 0xFF
    changed = replace(cap, body=bytes(body), holes=frozenset() if mode == "unmarked" else frozenset(marks))
    assert decode(changed.pack()) == data


def test_known_erasure_limit_and_failure_location():
    raw = random.Random(91).randbytes(500)
    cap = encode(raw)
    n = cap.blocks * 128
    exact = replace(cap, body=bytes(n) + cap.body[n:], holes=frozenset(range(n)))
    assert decode(exact.pack()) == raw
    extra = replace(exact, holes=exact.holes | {n + 2})
    with pytest.raises(Refused) as caught:
        decode(extra.pack())
    assert caught.value.blocks == [{"block": 2, "reason": "erasure_budget", "start": 222,
                                    "end": 333, "erasures": 129}]


def test_concentrated_damage_below_global_threshold_still_rejected():
    cap = encode(b"limited" * 40)
    broken = replace(cap, holes=frozenset(range(0, 129 * cap.blocks, cap.blocks)))
    stat = metrics(broken, cap.body)
    assert stat["damaged"] / stat["total"] < 0.07 and stat["margin"] == -1
    with pytest.raises(Refused):
        decode(broken.pack())


@pytest.mark.parametrize("bad", [(0,), (1,), (2,), (0, 1), (1, 2), (0, 2), (0, 1, 2)])
def test_header_survival(bad):
    cap = encode("石碑".encode())
    wire = bytearray(cap.pack())
    offsets = (0, HEADER + 128 * cap.blocks, len(wire) - HEADER)
    assert wire[:HEADER].isascii() and b"RECOVER" in wire[:HEADER]
    for copy in bad:
        p = offsets[copy]
        wire[p:p + HEADER] = b"\xff" * HEADER
    if len(bad) == 3:
        with pytest.raises(Refused, match="headers_lost"):
            decode(bytes(wire))
    else:
        assert len(unpack(bytes(wire)).intact) == 3 - len(bad)
        assert decode(bytes(wire)) == "石碑".encode()


def test_valid_but_conflicting_header():
    forged = encode(b"X").bootstrap + encode(b"Y").pack()[HEADER:]
    with pytest.raises(Refused, match="headers_disagree"):
        decode(forged)


def test_global_check_detects_valid_rs_and_valid_block_from_another_archive():
    a, b = encode(b"abc"), encode(b"XYZ")
    with pytest.raises(Refused, match="payload_hash"):
        decode(replace(a, body=b.body).pack())


def test_block_tag_detects_swapped_codewords_even_when_payload_is_zero():
    cap = encode(bytes(300))
    body = bytearray(cap.body)
    body[0::8], body[1::8] = body[1::8], body[0::8]
    with pytest.raises(Refused) as error:
        decode(replace(cap, body=bytes(body)).pack())
    assert [b["reason"] for b in error.value.blocks] == ["block_tag", "block_tag"]


def test_no_silent_truncation_even_if_declared_shorter_hash_matches():
    cap = encode(b"abcXYZ")
    changed = replace(cap, size=3, checksum=digest(b"abc"))
    with pytest.raises(Refused, match="padding"):
        decode(changed.pack())


def test_malformed_size_map_and_metadata():
    cap = damage(encode(b"x" * 900), "corner")
    wire = cap.pack()
    for bad in (b"", wire[:-1], wire[1:], wire + b"\x00", wire[:345] + wire[346:]):
        with pytest.raises(Refused):
            decode(bad)
    bad_map = bytearray(wire)
    bad_map[-HEADER - 1] ^= 128
    with pytest.raises(Refused, match="map_hash"):
        decode(bytes(bad_map))
    other = replace(cap, size=CHUNK * cap.blocks + 1)
    with pytest.raises(Refused, match="header_fields"):
        decode(other.pack())


def test_mixed_damage_with_portable_map():
    raw = random.Random(27).randbytes(1700)
    cap = encode(raw)
    mixed = damage(damage(cap, "corner"), "rot", rng=random.Random(992))
    stats = metrics(mixed, cap.body)
    assert stats["erased"] * 5 == len(cap.body)
    assert stats["errors"] == 16 * cap.blocks
    assert stats["margin"] >= 0
    actual = restore(unpack(mixed.pack()))
    assert actual.data == raw and sum(actual.errors) == stats["errors"]
    assert actual.erasures == stats["erased"]


@pytest.mark.parametrize("seed", range(24))
def test_outside_radius_no_silent_miscorrection(seed):
    rng = random.Random(seed)
    cap = encode(rng.randbytes(444))
    body = bytearray(cap.body)
    block = seed % cap.blocks
    for j in rng.sample(range(rs.N), 65 + seed):
        body[j * cap.blocks + block] ^= rng.randrange(1, 256)
    with pytest.raises(Refused) as err:
        decode(replace(cap, body=bytes(body)).pack())
    assert err.value.blocks[0]["block"] == block


def test_square_corner_maximum_and_first_failure():
    cap = encode(b"x" * 888)
    for count in range(982, 1025):
        holes = frozenset(corner(cap.s, count))
        damaged = replace(cap, holes=holes,
                          body=bytes(255 if i in holes else x for i, x in enumerate(cap.body)))
        if count == 982:
            assert decode(damaged.pack()) == b"x" * 888
        else:
            assert metrics(damaged, cap.body)["margin"] < 0
            if count == 983:
                with pytest.raises(Refused, match="blocks_failed"):
                    decode(damaged.pack())


def test_wire_mutable_buffer_bitrot_and_bad_header():
    source = b"raw bytes"
    wire = bytearray(encode(source).pack())
    wire[3] ^= 1
    for i in range(512):
        wire[HEADER + i] ^= 32
    assert decode(wire) == source
    assert decode(memoryview(wire)) == source
    wire[HEADER + 512] ^= 32
    with pytest.raises(Refused):
        decode(wire)


def test_zero_map_padding_is_enforced_even_when_hash_matches():
    cap = damage(encode(bytes(889)), "corner")
    wire = cap.pack()
    mask = bytearray(wire[2 * HEADER + len(cap.body):-HEADER])
    mask[-1] |= 1
    from edel_fossil.capsule import header
    h = header(cap.size, cap.s, cap.checksum, digest(mask))
    cut = 128 * cap.blocks
    forged = h + cap.body[:cut] + h + cap.body[cut:] + mask + h
    with pytest.raises(Refused, match="map_padding"):
        decode(forged)


def test_block_with_mixed_errors_at_extreme_erasure_limit():
    # 127 samples always define SOME polynomial. One more wrong sample must
    # be caught by the independent integrity gate even if RS interpolates it.
    cap = encode(bytes(888))
    holes = frozenset(range(cap.blocks * 128))
    body = bytearray(cap.body)
    body[cap.blocks * 128] ^= 1
    corrupt = replace(cap, body=bytes(body), holes=holes)
    with pytest.raises(Refused) as rejected:
        decode(corrupt.pack())
    assert rejected.value.blocks[0]["reason"] == "block_tag"
