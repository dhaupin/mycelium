"""0.4.0 cross-runtime bridge parity checked from the Python side."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parents[1]
NODE_SCRIPT = r"""
const fs = require('fs');
const path = require('path');
const root = process.argv[1];
const {
  MyceliumSnapshot,
  parseMycs4,
  canonicalJson
} = require(path.join(process.cwd(), 'integrations/vant/lib/mycelium-snapshot'));
(async () => {
  for (const codec of ['packed-residual-e8', 'packed-d4', 'scalar-int8', 'packed-e8']) {
    const source = path.join(root, `${codec}.mycs4`);
    const snapshot = await MyceliumSnapshot.load(source);
    const parsed = parseMycs4(fs.readFileSync(source));
    if (parsed.manifest.content_hash !== require('crypto')
      .createHash('sha256')
      .update(canonicalJson(Object.fromEntries(
        Object.entries(parsed.manifest).filter(
          ([key]) => !['content_hash', 'created', 'updated', 'keys', 'payloads'].includes(key)
        )
      )), 'utf8')
      .digest('hex')) {
      throw new Error('MYCS4 content hash is not self-consistent: ' + codec);
    }
    snapshot.save(path.join(root, `node-${codec}.mycs`));
  }
  for (const [codec, dim] of [['scalar-int8', 5], ['packed-d4', 12], ['packed-e8', 8]]) {
    const records = Array.from({ length: 4 }, (_, index) => ({
      key: `n${index}`,
      vector: Array.from({ length: dim }, (_, coord) =>
        Math.sin((index + 1) * (coord + 2))
      ),
      payload: { index }
    }));
    MyceliumSnapshot.create(dim, records, { codec }).save(
      path.join(root, `created-${codec}.mycs`)
    );
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
"""


def _export_fixture(directory: Path) -> None:
    for codec, dim in [
        ("packed-residual-e8", 8),
        ("packed-d4", 12),
        ("scalar-int8", 5),
        ("packed-e8", 8),
    ]:
        db_path = directory / f"{codec}.npz"
        db = MyceliumDB.open(
            db_path,
            dim=dim,
            compact=True,
            compact_codec=codec,
            auto_flush=False,
        )
        rng = np.random.default_rng(410 + dim)
        for index in range(4):
            db.put(
                f"k{index}",
                rng.normal(size=dim),
                {"index": index, "label": f"row {index}"},
            )
        db.build_payload_index()
        db.close()
        with MyceliumDB.open(db_path, readonly=True) as reader:
            reader.export_portable(directory / f"{codec}.mycs4", format="mycs4")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_python_reads_node_saved_mycs4_and_node_created_codecs(tmp_path):
    _export_fixture(tmp_path)
    proc = subprocess.run(
        ["node", "-e", NODE_SCRIPT, str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout

    for codec in ["packed-residual-e8", "packed-d4", "scalar-int8", "packed-e8"]:
        before = load_portable(tmp_path / f"{codec}.mycs4", apply_delta=False)
        after = load_portable(tmp_path / f"node-{codec}.mycs", apply_delta=False)
        assert after.format == "MYCS3"
        assert after.codec.codec_id == codec
        assert after.keys() == before.keys()
        assert after.payloads == before.payloads
        assert after.codes == before.codes
        assert np.array_equal(after.vectors, before.vectors)
        assert after.manifest["version"] == 2
        assert "content_hash" not in after.manifest
        assert "codec_descriptor" not in after.manifest

    for codec, dim in [("scalar-int8", 5), ("packed-d4", 12), ("packed-e8", 8)]:
        snapshot = load_portable(tmp_path / f"created-{codec}.mycs", apply_delta=False)
        assert snapshot.codec.codec_id == codec
        assert snapshot.count == 4
        assert snapshot.dim == dim
        assert snapshot.keys() == ["n0", "n1", "n2", "n3"]
        assert snapshot.nearest(snapshot.vectors[0], 1)[0].key == "n0"


def test_canonical_manifest_hash_handles_half_even_rounding(tmp_path):
    """The Node canonicalizer must match Python's .17e rounding."""
    if shutil.which("node") is None:
        pytest.skip("node is required")
    probe = 0.28669166564941406
    script = (
        "const m = require('./integrations/vant/lib/mycelium-snapshot');"
        f"process.stdout.write(m.canonicalNumber({probe!r}));"
    )
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    from mycelium.portable4 import canonical_json

    assert proc.stdout == canonical_json(probe)
