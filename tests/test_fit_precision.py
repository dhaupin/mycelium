"""The declared fit is float32, in every runtime.

A snapshot stores the fit as float32, so encoding, manifests, and reloads all
have to use that precision. These tests pin the rounding helpers and the
Python/JavaScript agreement that keeps artifacts identical across runtimes.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import numpy as np
import pytest

from mycelium.store.codec_registry import make_codec
from mycelium.store.packed import declared_center, declared_scale

ROOT = pathlib.Path(__file__).resolve().parents[1]

DECLARE_SCRIPT = """
const shared = require('./shared/codec-core');
const payload = JSON.parse(process.argv[1]);
console.log(JSON.stringify({
  center: payload.center.map((value) => shared.declareCenter([value])[0]),
  scale: payload.scale.map((value) => shared.declareScale(value)),
}));
"""


def _fit_inputs(seed: int = 5, count: int = 64) -> tuple[list, list]:
    rng = np.random.default_rng(seed)
    center = (rng.standard_normal(count) * 10 ** rng.uniform(-3, 3, count)).tolist()
    scale = (np.abs(rng.standard_normal(count)) * 10 ** rng.uniform(-8, 8, count)).tolist()
    return center, scale


def test_declared_center_rounds_to_float32_and_is_idempotent():
    raw = np.random.default_rng(1).standard_normal(32)
    rounded = declared_center(raw)
    assert rounded.dtype == np.float64
    assert np.array_equal(rounded, rounded.astype(np.float32).astype(np.float64))
    assert np.array_equal(declared_center(rounded), rounded)
    assert not np.array_equal(rounded, raw)


def test_declared_scale_never_shrinks_and_is_idempotent():
    _, raw = _fit_inputs()
    rounded = declared_scale(raw)
    assert np.all(rounded >= np.asarray(raw, dtype=np.float64))
    assert np.array_equal(rounded, rounded.astype(np.float32).astype(np.float64))
    assert np.array_equal(declared_scale(rounded), rounded)


def test_a_declared_fit_still_covers_its_training_vectors():
    rng = np.random.default_rng(7)
    for _ in range(50):
        blocks = rng.standard_normal((40, 8)) * 10 ** rng.uniform(-6, 6)
        center = declared_center(blocks.mean(axis=0))
        max_abs = np.abs(blocks - center[None]).max()
        scale = float(declared_scale(np.maximum(max_abs / 31, 1e-9)))
        assert max_abs / scale <= 31


def test_fitting_a_codec_leaves_a_float32_exact_fit():
    rng = np.random.default_rng(3)
    vectors = rng.standard_normal((48, 64))
    codec = make_codec("packed-residual-e8", 64, 6, 5).fit(vectors)
    center, scale = codec.fit_arrays()
    for values in (center, scale):
        assert np.array_equal(values, values.astype(np.float32).astype(np.float64))
    assert codec.describe()["base_center"] == center.tolist()
    assert codec.describe()["base_scale"] == scale.tolist()


def test_a_loaded_manifest_keeps_the_fit_it_declares():
    """An artifact already written declares its own fit; do not round it.

    Python, the browser, and the native bridge all have to read one artifact
    the same way, so a fit loaded from a manifest is used exactly as stored even
    when it is wider than the precision a fresh fit declares.
    """
    vectors = np.random.default_rng(4).standard_normal((32, 16))
    codec = make_codec("packed-e8", 16, 6).fit(vectors)
    manifest = dict(codec.describe())
    manifest["center"] = [value + 1e-12 for value in manifest["center"]]
    manifest["scale"] = [value * (1 + 1e-12) for value in manifest["scale"]]
    loaded = make_codec("packed-e8", 16, 6).load_fit(manifest)
    center, scale = loaded.fit_arrays()
    assert center.tolist() == manifest["center"]
    assert scale.tolist() == manifest["scale"]
    assert loaded.describe()["center"] == manifest["center"]
    assert loaded.describe()["scale"] == manifest["scale"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_javascript_declares_the_same_fit_as_python():
    center, scale = _fit_inputs()
    payload = json.dumps({"center": center, "scale": scale})
    proc = subprocess.run(
        ["node", "-e", DECLARE_SCRIPT, payload],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    result = json.loads(proc.stdout)
    assert result["center"] == declared_center(center).tolist()
    assert result["scale"] == declared_scale(scale).tolist()
