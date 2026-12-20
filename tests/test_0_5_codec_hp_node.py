"""Cross-runtime Node parity checks for the high-precision E8 codecs."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable_reader import load_portable
from mycelium.store.codec_hp import (
    PackedResidualE8HPCodec,
    PackedResidualE8LatticeCodec,
)

ROOT = Path(__file__).resolve().parents[1]
CODECS = (
    ("packed-residual-e8-hp", 12, "scalar"),
    ("packed-residual-e8-e8", 10, "e8"),
)
NODE_SCRIPT = r"""
const fs = require('fs');
const path = require('path');
const root = process.argv[1];
const {
  MyceliumSnapshot,
  parseMycs4,
  canonicalJson
} = require(path.join(process.cwd(), 'integrations/vant/lib/mycelium-snapshot'));
const crypto = require('crypto');
(async () => {
  for (const [codec, bits] of [
    ['packed-residual-e8-hp', 12],
    ['packed-residual-e8-e8', 10]
  ]) {
    for (const suffix of ['mycs3', 'mycs4']) {
      const source = path.join(root, `${codec}.${suffix}`);
      const snapshot = await MyceliumSnapshot.load(source);
      if (snapshot.codec !== codec) {
        throw new Error(`codec mismatch for ${source}: ${snapshot.codec}`);
      }
      if (snapshot.manifest.residual_bits !== bits) {
        throw new Error(`residual bits mismatch for ${source}`);
      }
      if (suffix === 'mycs4') {
        const parsed = parseMycs4(fs.readFileSync(source));
        const hash = crypto
          .createHash('sha256')
          .update(canonicalJson(Object.fromEntries(
            Object.entries(parsed.manifest).filter(
              ([key]) => !['content_hash', 'created', 'updated', 'keys', 'payloads'].includes(key)
            )
          )), 'utf8')
          .digest('hex');
        if (parsed.manifest.content_hash !== hash) {
          throw new Error(`MYCS4 content hash is not self-consistent: ${codec}`);
        }
      }
      snapshot.save(path.join(root, `node-${codec}-${suffix}.mycs`), { fsync: false });
    }
    const records = Array.from({ length: 5 }, (_, index) => ({
      key: `n${index}`,
      vector: Array.from({ length: 24 }, (_, coord) =>
        Math.sin((index + 1) * (coord + 2)) + (coord === 0 ? index * 2 : 0)
      ),
      payload: { index }
    }));
    MyceliumSnapshot.create(24, records, {
      codec,
      base_bits: 6,
      residual_bits: bits
    }).save(path.join(root, `created-${codec}.mycs`), { fsync: false });
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
"""


def _export_fixtures(directory: Path) -> None:
    for codec, residual_bits, _mode in CODECS:
        dim = 24
        db_path = directory / f"{codec}.npz"
        rng = np.random.default_rng(510 + residual_bits)
        vectors = rng.normal(size=(5, dim)).astype(np.float32)
        vectors[0, 0] = 40.0
        db = MyceliumDB.open(
            db_path,
            dim=dim,
            compact=True,
            compact_codec=codec,
            residual_bits=residual_bits,
            auto_flush=False,
            fsync=False,
            log=False,
        )
        for index, vector in enumerate(vectors):
            db.put(
                f"k{index}",
                vector,
                {"index": index, "label": f"row {index}"},
            )
        db.build_payload_index()
        db.close()
        with MyceliumDB.open(db_path, readonly=True) as reader:
            reader.export_portable(
                directory / f"{codec}.mycs3", format="mycs3", fsync=False
            )
            reader.export_portable(
                directory / f"{codec}.mycs4", format="mycs4", fsync=False
            )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_high_precision_codecs_round_trip_between_python_and_node(tmp_path):
    _export_fixtures(tmp_path)
    proc = subprocess.run(
        ["node", "-e", NODE_SCRIPT, str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout

    for codec, _residual_bits, _mode in CODECS:
        for suffix in ("mycs3", "mycs4"):
            before = load_portable(tmp_path / f"{codec}.{suffix}", apply_delta=False)
            after = load_portable(
                tmp_path / f"node-{codec}-{suffix}.mycs", apply_delta=False
            )
            assert after.format == "MYCS3"
            assert after.codec.codec_id == codec
            assert after.keys() == before.keys()
            assert after.payloads == before.payloads
            assert after.codes == before.codes
            assert np.array_equal(after.vectors, before.vectors)
            assert after.manifest["version"] == 2
            assert "content_hash" not in after.manifest
            assert "codec_descriptor" not in after.manifest

        created = load_portable(
            tmp_path / f"created-{codec}.mycs", apply_delta=False
        )
        assert created.codec.codec_id == codec
        assert created.count == 5
        assert created.dim == 24
        assert created.keys() == [f"n{index}" for index in range(5)]
        assert created.manifest["residual_mode"] == _mode
        assert created.codec.residual_bits == _residual_bits
        assert created.nearest(created.vectors[0], 1)[0].key == "n0"


FIT_PARITY_SCRIPT = r"""
import {
  fitE8HP, fitE8E8, encodeE8HP, decodeE8HP, encodeE8E8, decodeE8E8
} from './web/public/js/lane-codec.mjs';
const payload = JSON.parse(process.argv[1]);
const { vectors, kernel, baseBits, residualBits } = payload;
const fit = kernel === 'e8-hp' ? fitE8HP : fitE8E8;
const encode = kernel === 'e8-hp' ? encodeE8HP : encodeE8E8;
const decode = kernel === 'e8-hp' ? decodeE8HP : decodeE8E8;
const codec = fit(vectors, vectors[0].length, baseBits, residualBits);
const code = encode(codec, vectors[0]);
const decoded = Array.from(decode(codec, code));
console.log(JSON.stringify({
  nbytes: codec.nbytes,
  baseCenter: Array.from(codec.baseCenter),
  baseScale: Array.from(codec.baseScale),
  hex: Buffer.from(code).toString('hex'),
  decoded,
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
@pytest.mark.parametrize(
    "codec_cls,kernel",
    [
        (PackedResidualE8HPCodec, "e8-hp"),
        (PackedResidualE8LatticeCodec, "e8-e8"),
    ],
)
def test_browser_high_precision_fit_matches_python(codec_cls, kernel):
    rng = np.random.default_rng(412)
    dim = 24
    data = rng.normal(size=(14, dim)).astype(np.float32)
    vectors = [[float(value) for value in row] for row in data]
    for residual_bits in (10, 14, 16):
        codec = codec_cls(dim, 6, residual_bits).fit(data.astype(float))
        code = codec.encode(data[0].astype(float))
        decoded = codec.decode(code)
        payload = json.dumps(
            {
                "vectors": vectors,
                "kernel": kernel,
                "baseBits": 6,
                "residualBits": residual_bits,
            }
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", FIT_PARITY_SCRIPT, payload],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout
        result = json.loads(proc.stdout)
        assert result["nbytes"] == codec.nbytes
        center = np.asarray(codec.base.center, dtype=float).reshape(-1)
        scale = np.asarray(codec.base.scale, dtype=float).reshape(-1)
        assert np.allclose(result["baseCenter"], center, rtol=0, atol=1e-12)
        assert np.allclose(result["baseScale"], scale, rtol=0, atol=1e-12)
        assert result["hex"] == code.hex()
        assert np.allclose(result["decoded"], decoded, rtol=0, atol=1e-12)
