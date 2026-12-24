#!/usr/bin/env python3
"""Create a starter codec package outside the registry.

The scaffold writes only into the explicit ``--out`` directory. It never
registers a codec, edits a shared file, changes a default lane, or emits code
for a codec proposal JSON. Authors still implement both runtimes, generate
golden fixtures, and pass ``scripts/check_codec_parity.py`` before review.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CODEC_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
CLASS_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
GENERATED_FILES = (
    "python_codec.py",
    "test_codec_starter.py",
    "node_adapter.mjs",
    "golden_template.json",
    "README.md",
)


def default_class_name(codec_id: str) -> str:
    name = "".join(part.title() for part in codec_id.split("-"))
    if not name.endswith("Codec"):
        name += "Codec"
    return name


def _python_codec(codec_id: str, class_name: str, dim_multiple: int) -> str:
    return f'''"""Starter codec for ``{codec_id}``.

This file is a scaffold. Implement the TODOs, add tests, generate a golden
fixture, and pass ``scripts/check_codec_parity.py`` before proposing the codec.
"""

from __future__ import annotations

import numpy as np

CODEC_ID = "{codec_id}"
DIM_MULTIPLE = {dim_multiple}


class {class_name}:
    """Data-only codec contract for ``{codec_id}``."""

    codec_id = CODEC_ID

    def __init__(self, dim: int, base_bits: int = 6, residual_bits: int = 5):
        dim = int(dim)
        if dim <= 0 or dim % DIM_MULTIPLE:
            raise ValueError(f"dim must be a positive multiple of {{DIM_MULTIPLE}}")
        self.dim = dim
        self.base_bits = int(base_bits)
        self.residual_bits = int(residual_bits)
        # TODO: replace this placeholder width with the fixed code width rule.
        self._nbytes = dim
        self.center = np.zeros(dim, dtype=np.float32)
        self.scale = np.ones(dim, dtype=np.float32)

    @property
    def nbytes(self) -> int:
        return self._nbytes

    @property
    def compression_ratio(self) -> float:
        return float((self.dim * 4) / self.nbytes)

    def _check_vector(self, vector) -> np.ndarray:
        array = np.asarray(vector, dtype=float)
        if array.ndim != 1 or array.shape[0] != self.dim:
            raise ValueError(f"vector must have exactly {{self.dim}} coordinates")
        if not np.isfinite(array).all():
            raise ValueError("codec input must be finite")
        return array

    def fit(self, vectors):
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"fit expects an (N, {{self.dim}}) array")
        if len(array) == 0 or not np.isfinite(array).all():
            raise ValueError("fit input must be non-empty and finite")
        raise NotImplementedError("TODO: fit center and scale from the corpus")

    def fit_arrays(self):
        """Return flat center and scale arrays rounded to float32."""
        return (np.asarray(self.center, dtype="<f4").ravel(),
                np.asarray(self.scale, dtype="<f4").ravel())

    def load_fit(self, meta: dict):
        center = np.asarray(meta.get("center", []), dtype=np.float32)
        scale = np.asarray(meta.get("scale", []), dtype=np.float32)
        if center.size != self.dim or scale.size != self.dim:
            raise ValueError("manifest fit arrays do not match the codec dimension")
        if not np.isfinite(center).all() or not np.isfinite(scale).all():
            raise ValueError("manifest fit arrays must be finite")
        if np.any(scale <= 0):
            raise ValueError("manifest scale must be positive")
        self.center = center
        self.scale = scale
        return self

    def describe(self) -> dict:
        return {{
            "codec": self.codec_id,
            "dim": self.dim,
            "code_nbytes": self.nbytes,
            "n_blocks": 1,
            "center": [float(value) for value in self.center],
            "scale": [float(value) for value in self.scale],
        }}

    def encode(self, vector) -> bytes:
        self._check_vector(vector)
        raise NotImplementedError("TODO: encode one vector to fixed-width bytes")

    def decode(self, code: bytes) -> np.ndarray:
        if not isinstance(code, (bytes, bytearray, memoryview)):
            raise ValueError("code must be bytes")
        if len(code) != self.nbytes:
            raise ValueError(f"code must be {{self.nbytes}} bytes")
        raise NotImplementedError("TODO: decode fixed-width bytes to a vector")

    def encode_batch(self, vectors):
        return [self.encode(vector) for vector in vectors]

    def decode_batch(self, codes):
        return np.asarray([self.decode(code) for code in codes], dtype=float)
'''


def _starter_test(codec_id: str, class_name: str) -> str:
    return f'''"""Starter contract tests for ``{codec_id}``."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from python_codec import DIM_MULTIPLE, {class_name}


def test_constructor_rejects_bad_dimensions():
    with pytest.raises(ValueError, match="positive multiple"):
        {class_name}(0)


def test_encode_rejects_non_finite_and_wrong_width():
    codec = {class_name}(DIM_MULTIPLE)
    with pytest.raises(ValueError, match="finite"):
        codec.encode([float("nan")] * codec.dim)
    with pytest.raises(ValueError, match="coordinates"):
        codec.encode([0.0] * (codec.dim + 1))


def test_decode_rejects_wrong_code_width():
    codec = {class_name}(DIM_MULTIPLE)
    with pytest.raises(ValueError, match="bytes"):
        codec.decode(b"\\x00")


@pytest.mark.skip(reason="remove this skip after implementing encode/decode/fit")
def test_registered_codec_contract():
    from mycelium.store.codec_registry import validate_codec

    codec = {class_name}(8)
    report = validate_codec(codec)
    assert report["codec"] == codec.codec_id
    assert report["code_nbytes"] == codec.nbytes
'''


def _node_adapter(codec_id: str) -> str:
    return f'''// Starter Node/browser parity adapter for "{codec_id}".
//
// 1. Implement the shared codec in shared/codec-core.js (or a reviewed module
//    it imports) with the same fit fields and code width as Python.
// 2. Re-export codecFromManifest, encode, and decodeInto for this codec.
// 3. Add the codec id to the dispatch in scripts/codec_parity_node.mjs.
// 4. Generate a golden fixture and run:
//      python scripts/check_codec_parity.py --fixture <path>/golden.json
//
// The parity gate never runs this file directly; it runs shared/codec-core.js
// through scripts/codec_parity_node.mjs.

export const codecId = "{codec_id}";

export function codecFromManifest(_manifest) {{
  throw new Error("TODO: build the {codec_id} Node codec from its manifest");
}}

export function encode(_codec, _vector) {{
  throw new Error("TODO: encode one {codec_id} vector");
}}

export function decodeInto(_codec, _code, _out, _offset = 0) {{
  throw new Error("TODO: decode one {codec_id} code");
}}
'''


def _golden_template(codec_id: str, dim_multiple: int) -> str:
    return f'''{{
  "schema": "mycelium-codec-golden@1",
  "generator": "TODO: command that generated this fixture",
  "cases": [
    {{
      "name": "{codec_id}_d{dim_multiple}",
      "manifest": {{
        "codec": "{codec_id}",
        "dim": {dim_multiple},
        "code_nbytes": 0,
        "center": [],
        "scale": []
      }},
      "vectors": [],
      "codes_hex": [],
      "decoded_hex": []
    }}
  ]
}}
'''


def _readme(codec_id: str, class_name: str, out: Path) -> str:
    return f'''# Codec scaffold: `{codec_id}`

This directory was generated by `scripts/codec_scaffold.py`. It is a starter
package only. Nothing here is registered, and no default lane changes.

## Files

- `python_codec.py`: starter `{class_name}` class. Replace the placeholder
  width, fit, encode, and decode TODOs with real implementations.
- `test_codec_starter.py`: starter contract checks. Remove the skip after the
  implementation is complete.
- `node_adapter.mjs`: starter notes for the Node/browser adapter.
- `golden_template.json`: fixture shape for `mycelium-codec-golden@1`. Add
  real vectors, manifests, code bytes, and decoded bytes.
- `README.md`: this checklist.

## Next steps

1. Implement `fit`, `fit_arrays`, `load_fit`, `describe`, `encode`, `decode`,
   `encode_batch`, and `decode_batch` in `python_codec.py`. Reject non-finite
   input, wrong vector widths, and wrong code widths with `ValueError`.
2. Add the same codec to `shared/codec-core.js` and make Python and Node emit
   the same code bytes. Keep the code width fixed and manifest-driven.
3. Generate a golden fixture with at least two dimensions and both code hex and
   little-endian float32 decoded hex for every case. Replace
   `golden_template.json` or write `golden.json` beside it.
4. Run the single parity gate from the repository root:

   ```bash
   python scripts/check_codec_parity.py --fixture {out}/golden_template.json
   ```

   The gate checks Python and Node encode bytes, decoded coordinates, manifest
   width, and case shape. It must pass before a codec proposal is ready.
5. Register the codec only through review: add the Python registry entry in
   `mycelium/store/codec_registry.py`, add the Node/browser code, add golden
   fixtures and tests, update `docs/FORMAT.md` and `docs/CODECS.md`, and keep
   the codec opt-in. Never change the default lane directly.

A JSON proposal is data only. It never runs code, commands, modules, or URLs.
'''

def scaffold(
    codec_id: str,
    dim_multiple: int,
    out: Path,
    *,
    name: str | None = None,
    force: bool = False,
) -> Path:
    if not CODEC_ID.fullmatch(codec_id) or len(codec_id) > 64:
        raise ValueError(
            "codec-id must be lowercase letters, digits, and interior hyphens "
            "(for example packed-demo)"
        )
    if isinstance(dim_multiple, bool) or not isinstance(dim_multiple, int):
        raise ValueError("dim-multiple must be an integer")
    if dim_multiple < 1 or dim_multiple > 1024:
        raise ValueError("dim-multiple must be between 1 and 1024")
    if name is None:
        class_name = default_class_name(codec_id)
    else:
        if not CLASS_NAME.fullmatch(name):
            raise ValueError("name must be a valid ASCII class identifier")
        class_name = name

    out = Path(out)
    if out.exists() and not out.is_dir():
        raise ValueError(f"output path exists and is not a directory: {out}")
    if out.exists() and not force:
        raise ValueError(
            f"output directory already exists: {out} (pass --force to overwrite "
            "the scaffold files)"
        )
    out.mkdir(parents=True, exist_ok=True)
    # Every write is one of the fixed filenames directly inside --out.
    files = {
        "python_codec.py": _python_codec(codec_id, class_name, dim_multiple),
        "test_codec_starter.py": _starter_test(codec_id, class_name),
        "node_adapter.mjs": _node_adapter(codec_id),
        "golden_template.json": _golden_template(codec_id, dim_multiple),
        "README.md": _readme(codec_id, class_name, out),
    }
    for filename, text in files.items():
        target = out / filename
        if target.is_symlink():
            raise ValueError(f"refusing to write through a symlink: {target}")
        target.write_text(text, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--codec-id", required=True, help="lowercase codec id")
    parser.add_argument(
        "--dim-multiple",
        type=int,
        default=8,
        help="required dimension multiple (default: 8)",
    )
    parser.add_argument("--out", required=True, type=Path, help="output directory")
    parser.add_argument(
        "--name",
        default=None,
        help="optional class identifier for the Python codec class",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite the scaffold files in an existing output directory",
    )
    args = parser.parse_args(argv)
    try:
        out = scaffold(
            args.codec_id,
            args.dim_multiple,
            args.out,
            name=args.name,
            force=args.force,
        )
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"created codec scaffold {args.codec_id} in {out}")
    print("next: implement python_codec.py and the Node adapter, then run")
    print(f"  python scripts/check_codec_parity.py --fixture {out}/golden_template.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
