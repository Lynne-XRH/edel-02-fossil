import random

import pytest

from edel_fossil import rs


def test_primitive_cycle_and_known_low_degree_evaluations():
    assert set(rs.EXP[:255]) == set(range(1, 256))
    assert rs.MUL[128][2] == 0x1D
    assert rs.encode_word(bytes([1]) + bytes(126)) == bytes([1] * 255)
    assert rs.encode_word(bytes([0, 1]) + bytes(125))[:10] == bytes.fromhex("01020408102040801d3a")


@pytest.mark.parametrize("v", range(129))
def test_all_mixed_boundaries(v):
    rng = random.Random(700 + v)
    u = (128 - v) // 2
    coeff = rng.randbytes(127)
    word = bytearray(rs.encode_word(coeff))
    positions = rng.sample(range(255), u + v)
    for j in positions:
        word[j] ^= rng.randrange(1, 256)
    assert rs.decode_word(word, positions[:v]) == (coeff, u)


def test_zero_delta_erasures_and_exact_limit():
    word = rs.encode_word(bytes(127))
    assert rs.decode_word(word, range(128)) == (bytes(127), 0)
    with pytest.raises(rs.Uncorrectable, match="erasure_budget"):
        rs.decode_word(word, range(129))


def test_random_flips_even_when_the_same_bit_flips_twice():
    rng = random.Random(20261224)
    for _ in range(24):
        raw = rng.randbytes(127)
        word = bytearray(rs.encode_word(raw))
        touched = rng.sample(range(255), 64)
        for j in touched:
            word[j] ^= 1 << rng.randrange(8)
        word[touched[0]] ^= 3
        word[touched[0]] ^= 3
        assert rs.decode_word(word) == (raw, 64)


def test_batched_field_transform_matches_direct_polynomial_evaluation():
    rng = random.Random(123456)
    for size, basis, exponents in [(127, rs.FORWARD, range(255)),
                                   (255, rs.CHECK, range(1, 129)),
                                   (255, rs.INVERSE, range(0, -127, -1))]:
        coeff = rng.randbytes(size)
        points = [rs.EXP[k % 255] for k in exponents]
        assert rs._transform(coeff, basis) == bytes(rs.evaluate(coeff, x) for x in points)
