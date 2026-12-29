---
permalink: format-codecs
layout: default
title: "Packed codecs and lane ids"
description: "D4 and E8 lattice codecs, residual and high-recall encodings, rounding rules, lane ids, and transforms for the packed byte formats."
---

# Packed codecs and lane ids

Packed codec bytes and lane identities. See the [byte formats overview](/mycelium/format) for the other format pages, and [MYCS3 and MYCS4 portable snapshots](/mycelium/format-portable) for manifest fields.

## 4. Packed codecs

### 4.1 D4 lattice

`D4 = {x in Z^4 : sum(x) is even}`. Nearest-point decoding:

1. Round each coordinate to the nearest integer using round-half-to-even.
2. If the integer sum is even, that is the point.
3. Otherwise choose the coordinate with the largest absolute rounding deviation and move it one step away from the input: add 1 when the input is at or above the rounded value, else subtract 1.

`PackedD4Codec`:

- `n_blocks = dim / 4`; `limit = 2^(bits - 1) - 1`; `offset = 2^(bits - 1)`
- `bits_per_vector = n_blocks * 4 * bits`; `nbytes = ceil(bits_per_vector / 8)`

Encoding per block:

```text
scaled = (block - center[block]) / scale[block]
point  = nearest_d4(scaled)
point  = clip(point, -limit, limit)
if sum(point) is odd:
    i = argmax(abs(point))
    if point[i] > -limit: point[i] -= 1
    else:                 point[i] += 1
write point[i] + offset in bits, LSB-first
```

Decoding reverses the bit reads:

```text
value = read_bits(bits) - offset
decoded = value * scale[block] + center[block * 4 + i]
```

`scale` is one value per 4D block. `center` is one value per coordinate.

### 4.2 E8 lattice

`E8 = D8 union (D8 + (1/2, ..., 1/2))`. Nearest-point decoding:

1. Decode the point against D8: round each coordinate half-to-even, and if the sum is odd, move the coordinate with the largest absolute deviation one step away from the input.
2. Decode `point - 0.5` against D8, then add `0.5` back.
3. Choose the closer of the integer and half-integer candidates; ties go to the integer candidate.

`PackedE8Codec` base:

- `n_blocks = dim / 8`; `limit = 2^(base_bits - 1) - 1`; `base_offset = 2^(base_bits - 1)`
- `bits_per_block = 8 * base_bits + 1`; `base_nbytes = ceil(n_blocks * bits_per_block / 8)`

Encoding per block:

```text
scaled = (block - base_center[block]) / base_scale[block]
point  = nearest_e8(scaled)
parity = 1 if any coordinate is half-integer else 0
units  = floor(point)
units  = clip(units, -limit, limit)
if sum(units) is odd:
    for i in descending abs(units):
        if units[i] < limit:  units[i] += 1; break
        if units[i] > -limit: units[i] -= 1; break
write units[i] + base_offset in base_bits, then parity as 1 bit
```

Decoding:

```text
units[i] = read_bits(base_bits) - base_offset
parity   = read_bits(1)
decoded  = (units[i] + parity * 0.5) * base_scale[block] + base_center[block * 8 + i]
```

The standalone `packed-e8` codec is this base section: manifest `center`/`scale` and `bits`, code length `ceil(n_blocks * (8 * bits + 1) / 8)`.

`PackedResidualE8Codec` adds a per-vector residual:

```text
base_code = encode_base(vector)
base      = decode_base(base_code)
residual  = vector - base
scale     = max(max(abs(residual)) / residual_limit, 1e-12)
quantized = clip(rint(residual / scale), -residual_limit - 1, residual_limit)
```

`residual_limit = 2^(residual_bits - 1) - 1`. The base code is a whole `base_nbytes`-byte section; when `n_blocks * (8 * base_bits + 1)` is not a multiple of 8, the unused high bits of the last base byte are zero. The quantized residual values are written as `quantized + residual_offset` in `residual_bits`, starting at bit `base_nbytes * 8`, not at the last used base bit. The float32 residual scale follows the residual bits at byte offset `base_nbytes + residual_nbytes`.
Decode reads that trailer as a float32 and rejects a non-finite scale, and it rejects a non-finite result after reconstruction, so an arbitrary byte string of the right length fails closed instead of producing `NaN` distances.

Full code length:

```text
residual_nbytes = ceil(dim * residual_bits / 8)
code_nbytes     = base_nbytes + residual_nbytes + 4
```

### 4.2.1 High-recall residual E8 codecs

Two opt-in codecs extend the same base E8 fit at 2-16 residual bits per coordinate:

- `packed-residual-e8-hp`: scalar residual at `residual_bits` per coordinate; `residual_nbytes = ceil(dim * residual_bits / 8)` and `code_nbytes = base_nbytes + residual_nbytes + 4`, matching `packed-residual-e8`. The residual scale rounds to float32 before quantization and is stored as a little-endian float32 trailer.
- `packed-residual-e8-e8`: E8 lattice residual per 8D block with one parity/half bit; `residual_nbytes = ceil((dim / 8) * (8 * residual_bits + 1) / 8)` and `code_nbytes = base_nbytes + residual_nbytes + 4`.

Both manifests carry `codec`, `dim`, `base_bits`, `residual_bits`, `residual_mode` (`scalar` or `e8`), `n_blocks`, `base_nbytes`, `residual_nbytes`, `code_nbytes`, `base_offset`, `residual_offset`, `base_mask`, `residual_mask`, `base_center`, and `base_scale`. Invalid bit widths, mode/codec mismatches, bad block counts, wrong widths, or mismatched masks fail closed.

### 4.3 Rounding and parity rules

- Round-half-to-even is required for D4, D8, and residual quantization.
- Python uses `numpy.rint`; Node and the browser use the explicit `roundEven` helper. They must agree on exact halves.
- `floor` is required for E8 base units, not truncation toward zero.
- The parity repair loop is part of the format. It must use the same descending absolute-value order and the same first-eligible-coordinate rule in every language.
- Non-finite inputs (`NaN`, `+Inf`, `-Inf`) must be rejected before encoding.

### 4.4 Lane ids

A lane id is one of:

```text
d4.v1.d<dim>.b4.q<base_bits>
e8.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
e8-hp.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
e8-e8.v1.d<dim>.b8.q<base_bits>.r<residual_bits>
```

`e8` residual bits are 2-8; `e8-hp` and `e8-e8` residual bits are 2-16. All three residual kernels append `.r<residual_bits>` to the lane id.

An experimental transform appends one versioned tag:

```text
...t<transform_spec>-<transform>-s<seed>
```

Examples: `d4.v1.d64.b4.q6`, `e8.v1.d64.b8.q7.r5`, `d4.v1.d64.b4.q6.t1-hadamard-s123`.

The transform is a lane preprocessing step, not a codec or container change. `hadamard` works on any even lane dimension; the FWHT runs in contiguous blocks of the largest power-of-two divisor (64 for d64, 8 for d72, 128 for d384), so block-diagonal orthogonality preserves distances. The matrix comes from the seed; only seed and transform version are stored. Identity lanes keep their ids and hashes.

The `LaneSpec` canonical object is:

```json
{"base_bits": 6, "block": 8, "dim": 64, "fit": "per-block-center-scale",
 "kernel": "e8", "packing": "little-endian-contiguous", "residual_bits": 5, "spec": 1}
```

Non-identity lanes add `transform`, `transform_seed`, and `transform_spec`. `spec_hash` is `SHA-256(canonical_json(spec))` in lowercase hex. `lane_id` derives from `kernel`, `spec`, `dim`, `block`, `base_bits`, `residual_bits`, and the transform tag when present; `fit`, `packing`, and transform metadata are in the hash.

See [Canonical JSON and golden vectors](/mycelium/format-golden) for canonical JSON rules and byte-identical operations.
