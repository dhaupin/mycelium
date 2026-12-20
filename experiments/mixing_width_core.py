"""Experiment-only per-block residual-width codec for T277-CORE-JB37J.

The prototype keeps a 6-bit packed E8 base code and gives each 8D residual
block its own residual width from a fixed ladder.  A 3-bit header stores the
width of every block, a shared float32 scale is computed from the widest
needed block ratio, and each 8D block packs to exactly ``width`` bytes
because eight coordinates at ``width`` bits each are ``8 * width`` bits.

This module is a research prototype.  It is not a product codec, lane, or
snapshot format.
"""

from __future__ import annotations

import numpy as np

from mycelium.store.packed import PackedE8Codec

BLOCK_WIDTHS: tuple[int, ...] = (8, 10, 12, 14, 16)
WIDTH_BITS = 3
WIDTH_TO_CODE: dict[int, int] = {
    width: index for index, width in enumerate(BLOCK_WIDTHS)
}
WIDTH_CODE_TO_WIDTH: dict[int, int] = {
    index: width for width, index in WIDTH_TO_CODE.items()
}
SCALE_BYTES = 4
MAX_WIDTH = max(BLOCK_WIDTHS)
MAX_BITS = MAX_WIDTH


def header_bytes(n_blocks: int) -> int:
    """Return bytes needed for a 3-bit width header over ``n_blocks``."""
    if isinstance(n_blocks, bool) or not isinstance(n_blocks, (int, np.integer)):
        raise ValueError("n_blocks must be a non-negative integer")
    value = int(n_blocks)
    if value < 0:
        raise ValueError("n_blocks must be a non-negative integer")
    return (value * WIDTH_BITS + 7) // 8


def limit_for_width(width: int) -> int:
    """Return the symmetric integer limit for a residual bit width."""
    if isinstance(width, bool) or not isinstance(width, (int, np.integer)):
        raise ValueError("width must be an integer")
    value = int(width)
    if value < 2 or value > 16:
        raise ValueError("width must be between 2 and 16 bits")
    return (1 << (value - 1)) - 1


def _normalize_ladder(widths) -> tuple[int, ...]:
    if isinstance(widths, (int, np.integer, str, bytes)) or widths is None:
        raise ValueError("widths must be an iterable of integers")
    try:
        raw = tuple(widths)
    except TypeError as exc:
        raise ValueError("widths must be an iterable of integers") from exc
    if any(
        isinstance(width, bool) or not isinstance(width, (int, np.integer))
        for width in raw
    ):
        raise ValueError("widths must be an iterable of integers")
    ladder = tuple(int(width) for width in raw)
    if not ladder:
        raise ValueError("width ladder must not be empty")
    if any(width <= 0 or width % 2 or width > MAX_WIDTH for width in ladder):
        raise ValueError(f"widths must be positive even integers up to {MAX_WIDTH}")
    if any(right <= left for left, right in zip(ladder, ladder[1:])):
        raise ValueError("width ladder must be strictly increasing")
    if len(ladder) >= (1 << WIDTH_BITS):
        raise ValueError(
            f"width ladder supports at most {(1 << WIDTH_BITS) - 1} widths"
        )
    return ladder


def _validate_widths_array(
    widths: np.ndarray, ladder: tuple[int, ...], *, ndim: tuple[int, ...]
) -> np.ndarray:
    array = np.asarray(widths)
    if array.ndim not in ndim:
        expected = " or ".join(str(value) for value in ndim)
        raise ValueError(f"widths must have {expected} dimensions")
    if array.size == 0:
        return array.astype(np.int64, copy=False)
    if array.dtype.kind not in "iu":
        raise ValueError("widths must be an integer array")
    values = array.astype(np.int64, copy=False)
    if not np.all(np.isin(values, ladder)):
        raise ValueError("widths must come from the declared ladder")
    return values


def _required_scale(block_max: np.ndarray, limits: np.ndarray) -> np.ndarray:
    """Return the float64 scale, rounded up to its stored float32 value."""
    raw = np.maximum((block_max / limits).max(axis=1), 1e-12)
    with np.errstate(over="ignore", invalid="ignore"):
        scale32 = raw.astype(np.float32)
    if not np.all(np.isfinite(scale32)):
        raise ValueError("residual scale exceeds float32 range")
    rounded_down = scale32.astype(np.float64) < raw
    if np.any(rounded_down):
        bumped = np.nextafter(scale32[rounded_down], np.float32(np.inf))
        if not np.all(np.isfinite(bumped)):
            raise ValueError("residual scale exceeds float32 range")
        scale32[rounded_down] = bumped
        scale32 = scale32.astype(np.float32)
    scale = scale32.astype(np.float64)
    # Division and multiplication can differ by one ULP, so verify coverage
    # against the stored float32 scale and bump again if needed.
    for _ in range(4):
        short = np.any(block_max > limits * scale[:, None], axis=1)
        if not np.any(short):
            return scale
        with np.errstate(over="ignore", invalid="ignore"):
            bumped = np.nextafter(scale32[short], np.float32(np.inf))
        if not np.all(np.isfinite(bumped)):
            raise ValueError("residual scale exceeds float32 range")
        scale32[short] = bumped
        scale32 = scale32.astype(np.float32)
        scale[short] = bumped.astype(np.float64)
    if np.any(block_max > limits * scale[:, None]):
        raise ValueError("could not round residual scale upward to cover blocks")
    return scale


def allocate_block_widths(
    residual_blocks: np.ndarray,
    target_bits: int,
    widths=BLOCK_WIDTHS,
) -> tuple[np.ndarray, np.ndarray]:
    """Allocate per-block residual widths and one shared float32-stored scale.

    ``residual_blocks`` has shape ``(N, n_blocks, 8)``.  Each block of width
    ``w`` costs ``8 * w`` bits, so the residual payload is ``sum(widths)``
    bytes.  The allocator starts at the narrowest ladder width and greedily
    raises the block with the largest current required scale
    ``block_max / limit(width)`` until the bit budget is exhausted.  Ties
    choose the lower block index.  A budget above the maximum cost caps at
    the widest ladder width.
    """
    ladder = _normalize_ladder(widths)
    blocks = np.asarray(residual_blocks, dtype=float)
    if blocks.ndim != 3 or blocks.shape[2] != 8:
        raise ValueError("residual_blocks must have shape (N, n_blocks, 8)")
    if blocks.shape[1] <= 0:
        raise ValueError("residual_blocks must contain at least one block")
    if blocks.size and not np.all(np.isfinite(blocks)):
        raise ValueError("residual blocks must be finite")
    if isinstance(target_bits, bool) or not isinstance(
        target_bits, (int, np.integer)
    ):
        raise ValueError("target_bits must be an integer")
    target = int(target_bits)
    n_rows, n_blocks, _ = blocks.shape
    costs = np.asarray([8 * width for width in ladder], dtype=np.int64)
    min_total = int(costs[0]) * n_blocks
    if target < min_total:
        raise ValueError(
            f"target_bits {target} is below the minimum {min_total}"
        )
    if n_rows == 0:
        return (
            np.empty((0, n_blocks), dtype=np.int64),
            np.empty((0,), dtype=np.float64),
        )

    block_max = np.max(np.abs(blocks), axis=2)
    limits_by_level = np.asarray(
        [limit_for_width(width) for width in ladder], dtype=np.float64
    )
    levels = np.zeros((n_rows, n_blocks), dtype=np.int64)
    ratios = block_max / limits_by_level[0]
    remaining = np.full(n_rows, target - min_total, dtype=np.int64)

    while True:
        active = remaining > 0
        if not np.any(active):
            break
        next_levels = levels + 1
        can_advance = next_levels < len(ladder)
        safe_next = np.minimum(next_levels, len(ladder) - 1)
        increment_cost = costs[safe_next] - costs[levels]
        affordable = can_advance & (increment_cost <= remaining[:, None])
        candidates = np.where(affordable, ratios, -np.inf)
        best = candidates.max(axis=1)
        rows = active & np.isfinite(best)
        if not np.any(rows):
            break
        choice = np.argmax(candidates[rows], axis=1)
        row_indices = np.nonzero(rows)[0]
        levels[row_indices, choice] += 1
        remaining[row_indices] -= increment_cost[row_indices, choice]
        ratios[row_indices, choice] = (
            block_max[row_indices, choice]
            / limits_by_level[levels[row_indices, choice]]
        )

    allocated = np.asarray(ladder, dtype=np.int64)[levels]
    limits = limits_by_level[levels]
    scale = _required_scale(block_max, limits)
    return allocated, scale


def _pack_width_header_with_ladder(
    widths: np.ndarray, ladder: tuple[int, ...]
) -> np.ndarray:
    values = _validate_widths_array(widths, ladder, ndim=(2,))
    n_rows, n_blocks = values.shape
    hb = header_bytes(n_blocks)
    if hb == 0:
        return np.empty((n_rows, 0), dtype=np.uint8)
    mapping = {width: index for index, width in enumerate(ladder)}
    codes = np.zeros((n_rows, n_blocks), dtype=np.uint8)
    for width, code in mapping.items():
        codes[values == width] = code
    bits = np.zeros((n_rows, hb * 8), dtype=np.uint8)
    block_bits = bits[:, : n_blocks * WIDTH_BITS].reshape(
        n_rows, n_blocks, WIDTH_BITS
    )
    for bit in range(WIDTH_BITS):
        block_bits[:, :, bit] = (codes >> bit) & 1
    return np.packbits(bits, axis=1, bitorder="little").reshape(n_rows, hb)


def _unpack_width_header_with_ladder(
    header: np.ndarray, n_blocks: int, ladder: tuple[int, ...]
) -> np.ndarray:
    hb = header_bytes(n_blocks)
    array = np.asarray(header)
    if array.ndim != 2 or array.shape[1] != hb:
        raise ValueError(
            f"width header must have shape (N, {hb})"
        )
    if array.size and array.dtype.kind not in "iu":
        raise ValueError("width header must contain unsigned byte values")
    if array.size and (
        np.any(array < 0) or np.any(array > 255)
    ):
        raise ValueError("width header must contain unsigned byte values")
    n_rows = array.shape[0]
    if hb == 0:
        return np.empty((n_rows, 0), dtype=np.int64)
    bits = np.unpackbits(
        array.astype(np.uint8), axis=1, bitorder="little"
    )
    expected_bits = n_blocks * WIDTH_BITS
    if expected_bits < bits.shape[1] and np.any(bits[:, expected_bits:] != 0):
        raise ValueError("nonzero padding bits in width header")
    block_bits = bits[:, :expected_bits].reshape(
        n_rows, n_blocks, WIDTH_BITS
    )
    codes = np.zeros((n_rows, n_blocks), dtype=np.uint8)
    for bit in range(WIDTH_BITS):
        codes |= block_bits[:, :, bit].astype(np.uint8) << bit
    if np.any(codes >= len(ladder)):
        raise ValueError("invalid width code in header")
    return np.asarray(ladder, dtype=np.int64)[codes]


def pack_width_header(widths: np.ndarray) -> np.ndarray:
    """Pack default-ladder widths as 3-bit codes into uint8 bytes."""
    return _pack_width_header_with_ladder(widths, BLOCK_WIDTHS)


def unpack_width_header(header: np.ndarray, n_blocks: int) -> np.ndarray:
    """Unpack a 3-bit width header into default-ladder widths."""
    hb = header_bytes(n_blocks)
    _validate_header_shape(header, hb)
    return _unpack_width_header_with_ladder(header, n_blocks, BLOCK_WIDTHS)


def _validate_header_shape(header: np.ndarray, expected_bytes: int) -> None:
    array = np.asarray(header)
    if array.ndim != 2 or array.shape[1] != expected_bytes:
        raise ValueError(
            f"width header must have shape (N, {expected_bytes})"
        )


def _pack_residual_blocks(
    values: np.ndarray,
    widths: np.ndarray,
    ladder: tuple[int, ...],
    max_width: int,
) -> np.ndarray:
    n_rows, n_blocks = widths.shape
    padded = np.zeros((n_rows, n_blocks, max_width), dtype=np.uint8)
    if n_rows == 0:
        return padded
    for width in ladder:
        mask = widths == width
        if not np.any(mask):
            continue
        rows, columns = np.nonzero(mask)
        block_values = values[rows, columns]
        count = block_values.shape[0]
        bits = np.empty((count, 8, width), dtype=np.uint8)
        for shift in range(width):
            bits[:, :, shift] = ((block_values >> shift) & 1).astype(np.uint8)
        packed = np.packbits(
            bits.reshape(count, 8 * width), axis=1, bitorder="little"
        )
        padded[rows, columns, :width] = packed
    return padded


def _unpack_residual_blocks(
    flat: np.ndarray,
    block_offsets: np.ndarray,
    widths: np.ndarray,
    ladder: tuple[int, ...],
) -> np.ndarray:
    n_rows, n_blocks = widths.shape
    quantized = np.zeros((n_rows, n_blocks, 8), dtype=np.int64)
    for width in ladder:
        mask = widths == width
        if not np.any(mask):
            continue
        rows, columns = np.nonzero(mask)
        starts = block_offsets[rows, columns]
        byte_indices = starts[:, None] + np.arange(width, dtype=np.int64)[None, :]
        block_bytes = flat[byte_indices]
        count = block_bytes.shape[0]
        bits = np.unpackbits(
            block_bytes, axis=1, bitorder="little"
        )[:, : 8 * width].reshape(count, 8, width)
        unsigned = np.zeros((count, 8), dtype=np.int64)
        for shift in range(width):
            unsigned |= bits[:, :, shift].astype(np.int64) << shift
        quantized[rows, columns] = unsigned - (1 << (width - 1))
    return quantized


class BlockWidthResidualCodec:
    """Experiment-only E8 base + per-8D-block residual width codec."""

    codec_id = "block-width-residual-e8"

    def __init__(
        self,
        dim: int = 64,
        base_bits: int = 6,
        target_bits: int = 896,
        ladder=BLOCK_WIDTHS,
    ):
        if isinstance(dim, bool) or not isinstance(dim, (int, np.integer)):
            raise ValueError("dim must be a positive multiple of 8")
        dim_value = int(dim)
        if dim_value <= 0 or dim_value % 8:
            raise ValueError("dim must be a positive multiple of 8")
        normalized = _normalize_ladder(ladder)
        if isinstance(base_bits, bool) or not isinstance(
            base_bits, (int, np.integer)
        ):
            raise ValueError("base_bits must be an integer")
        base_bits_value = int(base_bits)
        self.base = PackedE8Codec(dim_value, bits=base_bits_value)
        if isinstance(target_bits, bool) or not isinstance(
            target_bits, (int, np.integer)
        ):
            raise ValueError("target_bits must be an integer")
        target_value = int(target_bits)
        self.dim = dim_value
        self.base_bits = base_bits_value
        self.ladder = normalized
        self.n_blocks = dim_value // 8
        self.target_bits = target_value
        self.base_nbytes = int(self.base.nbytes)
        self.header_nbytes = header_bytes(self.n_blocks)
        self.scale_bytes = SCALE_BYTES
        min_bits = 8 * self.n_blocks * normalized[0]
        max_bits = 8 * self.n_blocks * normalized[-1]
        if target_value < min_bits or target_value > max_bits:
            raise ValueError(
                f"target_bits must be between {min_bits} and {max_bits}"
            )
        self.nbytes_min = (
            self.base_nbytes
            + self.header_nbytes
            + self.scale_bytes
            + self.n_blocks * normalized[0]
        )
        self.nbytes_max = (
            self.base_nbytes
            + self.header_nbytes
            + self.scale_bytes
            + self.n_blocks * normalized[-1]
        )
        self._ladder_array = np.asarray(normalized, dtype=np.int64)
        self._limit_array = np.asarray(
            [limit_for_width(width) for width in normalized], dtype=np.int64
        )

    def _level_indices(self, widths: np.ndarray) -> np.ndarray:
        return np.searchsorted(self._ladder_array, widths)

    def bytes_for_widths(self, widths: np.ndarray) -> np.ndarray:
        """Return code bytes for each width row (base + header + scale + sum)."""
        values = _validate_widths_array(widths, self.ladder, ndim=(1, 2))
        if values.shape[-1] != self.n_blocks:
            raise ValueError(
                f"widths must hold {self.n_blocks} blocks on their last axis"
            )
        result = (
            self.base_nbytes
            + self.header_nbytes
            + self.scale_bytes
            + values.sum(axis=-1)
        )
        return result.astype(np.int64, copy=False)

    def fit(self, vectors) -> "BlockWidthResidualCodec":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if len(array) == 0:
            raise ValueError("fit requires at least one vector")
        if not np.all(np.isfinite(array)):
            raise ValueError("codec input must be finite")
        self.base.fit(array)
        return self

    def _validate_vectors(self, vectors) -> np.ndarray:
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if array.size and not np.all(np.isfinite(array)):
            raise ValueError("codec input must be finite")
        return array

    def encode_batch(self, vectors) -> list[bytes]:
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before encoding")
        array = self._validate_vectors(vectors)
        if len(array) == 0:
            return []
        base_codes = self.base.encode_batch(array)
        base_decoded = self.base.decode_batch(base_codes)
        residual = array - base_decoded
        blocks = residual.reshape(len(array), self.n_blocks, 8)
        widths, scale = allocate_block_widths(
            blocks, self.target_bits, self.ladder
        )
        header = _pack_width_header_with_ladder(widths, self.ladder)
        limits = self._limit_array[self._level_indices(widths)]
        offsets = (1 << (widths - 1)).astype(np.int64)
        scaled = blocks / scale[:, None, None]
        quantized = np.clip(
            np.rint(scaled),
            -limits[:, :, None],
            limits[:, :, None],
        ).astype(np.int64)
        unsigned = quantized + offsets[:, :, None]
        padded = _pack_residual_blocks(
            unsigned, widths, self.ladder, int(self._ladder_array[-1])
        )
        scale_values = np.asarray(scale, dtype="<f4").reshape(len(array))
        scale_bytes = np.ascontiguousarray(scale_values).view(np.uint8).reshape(
            len(array), self.scale_bytes
        )
        codes: list[bytes] = []
        for row in range(len(array)):
            residual_parts = [
                padded[row, block, : int(widths[row, block])].tobytes()
                for block in range(self.n_blocks)
            ]
            codes.append(
                bytes(base_codes[row])
                + header[row].tobytes()
                + scale_bytes[row].tobytes()
                + b"".join(residual_parts)
            )
        return codes

    def decode_batch(self, codes) -> np.ndarray:
        if self.base.center is None or self.base.scale is None:
            raise RuntimeError("fit the codec before decoding")
        if isinstance(codes, (bytes, bytearray, memoryview, np.bytes_)):
            raise ValueError("codes must be a sequence of code byte strings")
        normalized: list[bytes] = []
        for code in codes:
            if not isinstance(code, (bytes, bytearray, memoryview, np.bytes_)):
                raise ValueError("codes must contain bytes-like entries")
            normalized.append(bytes(code))
        if not normalized:
            return np.empty((0, self.dim), dtype=float)
        prefix_len = self.base_nbytes + self.header_nbytes + self.scale_bytes
        if any(len(code) < prefix_len for code in normalized):
            raise ValueError("code is shorter than its fixed prefix")
        prefix = np.frombuffer(
            b"".join(code[:prefix_len] for code in normalized),
            dtype=np.uint8,
        ).reshape(len(normalized), prefix_len)
        header = prefix[
            :, self.base_nbytes : self.base_nbytes + self.header_nbytes
        ]
        widths = _unpack_width_header_with_ladder(
            header, self.n_blocks, self.ladder
        )
        scale_start = self.base_nbytes + self.header_nbytes
        scale_bytes = np.ascontiguousarray(prefix[:, scale_start:prefix_len])
        scale = np.frombuffer(
            scale_bytes.tobytes(), dtype="<f4"
        ).astype(np.float64)
        if not np.all(np.isfinite(scale)):
            raise ValueError("non-finite scale in code")
        expected_lengths = prefix_len + widths.sum(axis=1)
        for row, (code, expected) in enumerate(
            zip(normalized, expected_lengths)
        ):
            if len(code) != int(expected):
                raise ValueError(
                    "code length does not match the widths in its header"
                )
        base_codes = [code[: self.base_nbytes] for code in normalized]
        base = self.base.decode_batch(base_codes)
        residual_blob = b"".join(code[prefix_len:] for code in normalized)
        flat = np.frombuffer(residual_blob, dtype=np.uint8)
        row_lengths = widths.sum(axis=1)
        row_offsets = np.concatenate(
            (
                np.zeros(1, dtype=np.int64),
                np.cumsum(row_lengths, dtype=np.int64)[:-1],
            )
        )
        block_offsets = (
            row_offsets[:, None]
            + np.cumsum(widths, axis=1, dtype=np.int64)
            - widths
        )
        quantized = _unpack_residual_blocks(
            flat, block_offsets, widths, self.ladder
        )
        residual = quantized.reshape(len(normalized), self.dim).astype(
            np.float64
        ) * scale[:, None]
        decoded = base + residual
        if not np.all(np.isfinite(decoded)):
            raise ValueError("non-finite decoded values")
        return decoded
