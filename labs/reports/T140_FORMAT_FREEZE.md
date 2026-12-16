# T140: format freeze for the 0.3.0 window

Date: 2026-12-13

The 0.2.0 containers and codec descriptors are frozen before the 0.3.0 release.
No existing magic, header version, or default descriptor changes.

## Frozen identifiers

| Surface | Value |
| --- | --- |
| `MYCS1` | `b"MYCS1\n"` |
| `MYCS2` | `b"MYCS2\n"` |
| `MYCS3` | `b"MYCS3\n"` |
| `MYCS4` | `b"MYCS4\n"`, header version 1 |
| `MYCD1` | `b"MYCD1\n"` |
| `MYCD2` | `b"MYCD2\n"` |
| `MYCD3` | `b"MYCD3\n"` |
| Snapshot meta | version 1 |

Default fitted descriptors:

- `packed-residual-e8`, dim 128, 6 base bits / 5 residual bits:
  `f02bc9889ccd868f1c180759836c023da7e414e01e59a78328302e9f0fdd66ab`
- `packed-d4`, dim 64, 6 bits:
  `5de13146673182d88c8a3d16cb151202177dec37383c762a6e36b6f8dcb9594d`

Snapshot meta keeps optional `vector_dtype` and `persist_index` fields. Older
readers ignore them; new readers default missing fields to `float64` and
`persist_index=true`.

## Test

`tests/test_format_freeze.py` asserts every magic, the snapshot version, both
descriptor digests, and the optional snapshot metadata fields.

## Release note

The version remained `0.2.0` in this change; the 0.3.0 release later included
the version bump, changelog cut, tag, and normal publish gate.
