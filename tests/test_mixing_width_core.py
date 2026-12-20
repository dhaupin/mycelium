"""Tests for the T277 experiment-only block-width residual codec."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.mixing_width_core import (
    BLOCK_WIDTHS,
    SCALE_BYTES,
    WIDTH_BITS,
    WIDTH_CODE_TO_WIDTH,
    WIDTH_TO_CODE,
    BlockWidthResidualCodec,
    allocate_block_widths,
    header_bytes,
    limit_for_width,
    pack_width_header,
    unpack_width_header,
)

BUDGETS = (512, 640, 768, 832, 896, 960, 1024)


def _fitted_codec(target_bits: int = 896, seed: int = 7):
    rng = np.random.default_rng(seed)
    train = rng.normal(size=(80, 64))
    codec = BlockWidthResidualCodec(target_bits=target_bits)
    codec.fit(train)
    return codec, train, rng


def _code_widths(codec: BlockWidthResidualCodec, codes: list[bytes]) -> np.ndarray:
    header = np.frombuffer(
        b"".join(
            code[
                codec.base_nbytes : codec.base_nbytes + codec.header_nbytes
            ]
            for code in codes
        ),
        dtype=np.uint8,
    ).reshape(len(codes), codec.header_nbytes)
    return unpack_width_header(header, codec.n_blocks)


def test_constants_and_limits():
    assert BLOCK_WIDTHS == (8, 10, 12, 14, 16)
    assert WIDTH_BITS == 3
    assert SCALE_BYTES == 4
    assert WIDTH_TO_CODE == {8: 0, 10: 1, 12: 2, 14: 3, 16: 4}
    assert WIDTH_CODE_TO_WIDTH == {0: 8, 1: 10, 2: 12, 3: 14, 4: 16}
    assert [limit_for_width(width) for width in BLOCK_WIDTHS] == [
        127,
        511,
        2047,
        8191,
        32767,
    ]
    assert header_bytes(0) == 0
    assert header_bytes(1) == 1
    assert header_bytes(7) == 3
    assert header_bytes(8) == 3
    with pytest.raises(ValueError):
        header_bytes(-1)
    with pytest.raises(ValueError):
        header_bytes(True)
    for bad in (1, 0, 17, True):
        with pytest.raises(ValueError):
            limit_for_width(bad)


def test_width_header_roundtrip_and_validation():
    widths = np.asarray(
        [
            [8, 10, 12, 14, 16, 8, 10, 16],
            [16, 16, 10, 8, 14, 12, 12, 10],
        ],
        dtype=np.int64,
    )
    header = pack_width_header(widths)
    assert header.shape == (2, 3)
    assert header.dtype == np.uint8
    restored = unpack_width_header(header, 8)
    assert np.array_equal(restored, widths)

    # Seven blocks use 21 bits in 3 bytes; bits 21..23 must stay zero.
    seven = widths[:, :7]
    header_seven = pack_width_header(seven)
    assert header_seven.shape == (2, 3)
    assert np.array_equal(unpack_width_header(header_seven, 7), seven)
    padded = header_seven.copy()
    padded[0, 2] |= np.uint8(1 << 5)
    with pytest.raises(ValueError, match="padding"):
        unpack_width_header(padded, 7)

    invalid_code = header.copy()
    invalid_code[0, 0] = (invalid_code[0, 0] & np.uint8(0xF8)) | np.uint8(5)
    with pytest.raises(ValueError, match="invalid width code"):
        unpack_width_header(invalid_code, 8)

    with pytest.raises(ValueError):
        pack_width_header(np.full((1, 8), 9, dtype=np.int64))
    with pytest.raises(ValueError):
        pack_width_header(np.full((1, 8), 8.0))
    with pytest.raises(ValueError):
        pack_width_header(np.full(8, 8, dtype=np.int64))
    with pytest.raises(ValueError):
        unpack_width_header(np.zeros((2, 2), dtype=np.uint8), 8)
    with pytest.raises(ValueError):
        unpack_width_header(np.zeros((2, 3), dtype=float), 8)
    with pytest.raises(ValueError):
        unpack_width_header(np.full((2, 3), 256, dtype=np.int64), 8)


def test_allocate_widths_budget_and_tie_break():
    blocks = np.full((1, 4, 8), 0.5)
    # Minimum is 8 bits * 4 blocks * 8 coordinates = 256 bits.
    widths, scale = allocate_block_widths(blocks, 256 + 32)
    assert widths.dtype == np.int64
    assert scale.dtype == np.float64
    assert widths.tolist() == [[10, 10, 8, 8]]
    assert int(8 * widths.sum()) <= 288
    limits = np.asarray([[limit_for_width(int(w)) for w in row] for row in widths])
    block_max = np.abs(blocks).max(axis=2)
    assert np.all(block_max <= limits * scale[:, None])
    assert np.array_equal(scale, scale.astype(np.float32).astype(np.float64))

    widths, scale = allocate_block_widths(blocks, 256)
    assert widths.tolist() == [[8, 8, 8, 8]]
    widths, _ = allocate_block_widths(blocks, 10_000)
    assert widths.tolist() == [[16, 16, 16, 16]]

    # Unequal blocks allocate the first step to the largest block.
    uneven = np.zeros((1, 4, 8))
    uneven[0, 0, 0] = 4.0
    uneven[0, 1, 0] = 1.0
    uneven[0, 2, 0] = 1.0
    uneven[0, 3, 0] = 1.0
    widths, scale = allocate_block_widths(uneven, 256 + 16)
    assert widths.tolist() == [[10, 8, 8, 8]]
    limits = np.asarray([[limit_for_width(int(w)) for w in row] for row in widths])
    block_max = np.abs(uneven).max(axis=2)
    assert np.all(block_max <= limits * scale[:, None])

    with pytest.raises(ValueError):
        allocate_block_widths(blocks, 255)
    with pytest.raises(ValueError):
        allocate_block_widths(np.ones((1, 4, 8)), 256, widths=(8, 10, 10))
    with pytest.raises(ValueError):
        allocate_block_widths(np.ones((1, 4, 8)), 256, widths=(0, 8))
    with pytest.raises(ValueError):
        allocate_block_widths(np.ones((1, 4, 7)), 256)
    with pytest.raises(ValueError):
        allocate_block_widths(np.ones((0, 4, 8)), 255)
    bad = blocks.copy()
    bad[0, 0, 0] = np.nan
    with pytest.raises(ValueError):
        allocate_block_widths(bad, 256)
    with pytest.raises(ValueError):
        allocate_block_widths(blocks, 256.0)


def test_allocate_widths_empty_and_zero_blocks():
    empty = np.empty((0, 8, 8))
    widths, scale = allocate_block_widths(empty, 640)
    assert widths.shape == (0, 8)
    assert scale.shape == (0,)

    zeros = np.zeros((2, 8, 8))
    widths_a, scale_a = allocate_block_widths(zeros, 640)
    widths_b, scale_b = allocate_block_widths(zeros, 640)
    assert np.array_equal(widths_a, widths_b)
    assert np.array_equal(scale_a, scale_b)
    assert np.all(np.isin(widths_a, BLOCK_WIDTHS))
    assert int(8 * widths_a.sum(axis=1).max()) <= 640
    assert np.all(np.isfinite(scale_a)) and np.all(scale_a > 0)
    assert np.array_equal(
        scale_a, scale_a.astype(np.float32).astype(np.float64)
    )


def test_codec_metadata_and_bytes_formula():
    codec = BlockWidthResidualCodec(target_bits=896)
    assert codec.codec_id == "block-width-residual-e8"
    assert codec.dim == 64
    assert codec.n_blocks == 8
    assert codec.base_bits == 6
    assert codec.base_nbytes == 49
    assert codec.header_nbytes == 3
    assert codec.scale_bytes == 4
    assert codec.target_bits == 896
    assert codec.nbytes_min == 49 + 3 + 4 + 64
    assert codec.nbytes_max == 49 + 3 + 4 + 128
    widths = np.asarray(
        [[8] * 8, [16] * 8, [12] * 8, [10, 12, 14, 16, 8, 10, 12, 14]],
        dtype=np.int64,
    )
    expected = (
        49 + 3 + 4 + widths.sum(axis=1)
    )
    assert codec.bytes_for_widths(widths).tolist() == expected.tolist()
    assert int(codec.bytes_for_widths(widths[0])) == 120
    with pytest.raises(ValueError):
        codec.bytes_for_widths(np.full((2, 7), 8, dtype=np.int64))
    with pytest.raises(ValueError):
        codec.bytes_for_widths(np.full((8,), 9, dtype=np.int64))
    with pytest.raises(ValueError):
        codec.bytes_for_widths(np.full((8,), 8.0))
    for bad_target in (511, 1025, True):
        with pytest.raises(ValueError):
            BlockWidthResidualCodec(target_bits=bad_target)
    for bad_dim in (0, 63, 65, True):
        with pytest.raises(ValueError):
            BlockWidthResidualCodec(dim=bad_dim)
    with pytest.raises(ValueError):
        BlockWidthResidualCodec(base_bits=9)
    with pytest.raises(ValueError):
        BlockWidthResidualCodec(ladder=(8, 10, 10))
    with pytest.raises(ValueError):
        BlockWidthResidualCodec(ladder=(8.5, 10))
    with pytest.raises(ValueError):
        BlockWidthResidualCodec(ladder=(0, 8))
    with pytest.raises(ValueError):
        BlockWidthResidualCodec(ladder=8)


def test_roundtrip_and_budgets():
    rng = np.random.default_rng(11)
    train = rng.normal(size=(80, 64))
    probe = rng.normal(size=(24, 64))
    previous_widths = None
    previous_mse = None
    previous_bytes = None
    for target_bits in BUDGETS:
        codec = BlockWidthResidualCodec(target_bits=target_bits).fit(train)
        codes = codec.encode_batch(probe)
        assert len(codes) == len(probe)
        widths = _code_widths(codec, codes)
        assert np.all(np.isin(widths, BLOCK_WIDTHS))
        assert int(8 * widths.sum(axis=1).max()) <= target_bits
        expected_lengths = codec.bytes_for_widths(widths)
        assert [len(code) for code in codes] == expected_lengths.tolist()
        assert all(codec.nbytes_min <= len(code) <= codec.nbytes_max for code in codes)
        prefix_len = codec.base_nbytes + codec.header_nbytes + codec.scale_bytes
        assert all(len(code) == prefix_len + int(widths[row].sum()) for row, code in enumerate(codes))

        decoded = codec.decode_batch(codes)
        assert decoded.shape == probe.shape
        assert decoded.dtype == np.float64
        assert np.all(np.isfinite(decoded))
        mse = float(np.mean(np.sum((probe - decoded) ** 2, axis=1)))
        mean_bytes = float(np.mean([len(code) for code in codes]))
        if previous_widths is not None:
            assert np.all(widths >= previous_widths)
            assert mse <= previous_mse + 1e-10
            assert mean_bytes >= previous_bytes
        previous_widths = widths
        previous_mse = mse
        previous_bytes = mean_bytes
    assert previous_mse is not None and previous_mse < 1e-4


def test_decode_matches_reconstructed_residual_formula():
    codec, _, rng = _fitted_codec(target_bits=896, seed=19)
    probe = rng.normal(size=(1, 64))
    code = codec.encode_batch(probe)[0]
    header = np.frombuffer(
        code[codec.base_nbytes : codec.base_nbytes + codec.header_nbytes],
        dtype=np.uint8,
    ).reshape(1, codec.header_nbytes)
    widths = unpack_width_header(header, codec.n_blocks)[0]
    prefix_len = codec.base_nbytes + codec.header_nbytes + codec.scale_bytes
    scale = float(
        np.frombuffer(
            code[
                codec.base_nbytes + codec.header_nbytes : prefix_len
            ],
            dtype="<f4",
        )[0]
    )
    base = codec.base.decode_batch([code[: codec.base_nbytes]])[0]
    residual = np.empty(codec.dim, dtype=np.float64)
    cursor = prefix_len
    limits = []
    for block, width in enumerate(widths):
        width = int(width)
        block_bytes = np.frombuffer(
            code[cursor : cursor + width], dtype=np.uint8
        )
        bits = np.unpackbits(block_bytes, bitorder="little").reshape(8, width)
        unsigned = np.zeros(8, dtype=np.int64)
        for shift in range(width):
            unsigned |= bits[:, shift].astype(np.int64) << shift
        q = unsigned - (1 << (width - 1))
        limits.append(limit_for_width(width))
        assert np.all(np.abs(q) <= limits[-1])
        residual[block * 8 : (block + 1) * 8] = q.astype(float) * scale
        cursor += width
    assert cursor == len(code)
    expected = base + residual
    decoded = codec.decode_batch([code])[0]
    assert np.allclose(decoded, expected, rtol=0.0, atol=1e-12)


def test_codec_empty_batch_and_fit_validation():
    codec = BlockWidthResidualCodec().fit(np.ones((2, 64)))
    assert codec.encode_batch(np.empty((0, 64))) == []
    decoded = codec.decode_batch([])
    assert decoded.shape == (0, 64)
    assert decoded.dtype == float
    with pytest.raises(ValueError):
        codec.encode_batch(np.ones((2, 63)))
    with pytest.raises(ValueError):
        codec.encode_batch(np.ones((2, 64)) * np.nan)
    with pytest.raises(ValueError):
        BlockWidthResidualCodec().fit(np.empty((0, 64)))
    with pytest.raises(ValueError):
        codec.fit(np.ones((2, 63)))
    with pytest.raises(ValueError):
        codec.fit(np.ones((2, 64)) * np.inf)


def test_codec_requires_fit_and_rejects_malformed_codes():
    unfitted = BlockWidthResidualCodec()
    with pytest.raises(RuntimeError):
        unfitted.encode_batch(np.ones((1, 64)))
    with pytest.raises(RuntimeError):
        unfitted.decode_batch([b"\x00" * 120])

    codec, _, rng = _fitted_codec(target_bits=768, seed=23)
    code = codec.encode_batch(rng.normal(size=(1, 64)))[0]

    with pytest.raises(ValueError):
        codec.decode_batch([code[:-1]])
    with pytest.raises(ValueError):
        codec.decode_batch([code + b"\x00"])
    with pytest.raises(ValueError):
        codec.decode_batch([code[:10]])
    with pytest.raises(ValueError):
        codec.decode_batch([code, code[:5]])
    with pytest.raises(ValueError):
        codec.decode_batch([code.decode("latin1")])
    with pytest.raises(ValueError):
        codec.decode_batch(code)
    with pytest.raises(ValueError):
        codec.decode_batch([123])

    invalid_header = bytearray(code)
    header_offset = codec.base_nbytes
    invalid_header[header_offset] = (invalid_header[header_offset] & 0xF8) | 5
    with pytest.raises(ValueError):
        codec.decode_batch([bytes(invalid_header)])

    scale_offset = codec.base_nbytes + codec.header_nbytes
    for bad_scale in (np.float32(np.inf), np.float32(np.nan)):
        bad = bytearray(code)
        bad[scale_offset : scale_offset + 4] = bad_scale.tobytes()
        with pytest.raises(ValueError, match="non-finite scale"):
            codec.decode_batch([bytes(bad)])
