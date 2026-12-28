"""Cross-language checks for the browser sync layer.

The browser codec must interoperate with ``gistory-sync`` in both directions,
and the browser's pool progress must agree with ``mycelium.views.pool_progress``
on the same haul. Both run the real ``web/public/js`` modules under Node.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gistory_sync import decrypt_payload, derive_key, encrypt_payload

from mycelium.forage import expand_units, generate_keypair, run_foray, shard_id
from mycelium.pools import official_pools
from mycelium.symbiont import SymbiontConfig, run_symbiont
from mycelium.views import pool_progress

ROOT = Path(__file__).resolve().parents[1]
CODEC = ROOT / "web" / "public" / "js" / "gistory-codec.mjs"
PROGRESS = ROOT / "web" / "public" / "js" / "forage-progress.mjs"
CATALOG = ROOT / "web" / "public" / "data" / "pools.json"
NODE = shutil.which("node")

requires_node = pytest.mark.skipif(NODE is None, reason="node is required for the browser codec checks")


def _run_node(script: str, env: dict[str, str] | None = None) -> str:
    merged = dict(os.environ)
    merged.update(env or {})
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=merged,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@requires_node
def test_browser_codec_matches_gistory_sync_both_ways():
    passphrase = "vector-passphrase"
    chain = "vec-chain-0001"
    key = derive_key(passphrase, chain)
    sample = {
        "colony": "mycelium-colony@1",
        "devices": {"a": {"name": "device-a"}},
        "blob": "x" * 300,
    }
    python_payload = encrypt_payload(sample, key)
    script = f"""
const codec = await import({json.dumps(CODEC.as_uri())});
const pass = process.env.MYC_PASS, chain = process.env.MYC_CHAIN;
const bytes = await codec.deriveKeyBytes(pass, chain);
const key = await codec.deriveKey(pass, chain);
const dec = await codec.decryptPayload(process.env.MYC_PAYLOAD, key);
const enc = await codec.encryptPayload(dec, key);
process.stdout.write(JSON.stringify({{ keyHex: codec.bytesToHex(bytes), dec, enc }}));
"""
    out = json.loads(
        _run_node(
            script,
            {"MYC_PASS": passphrase, "MYC_CHAIN": chain, "MYC_PAYLOAD": python_payload},
        )
    )
    assert out["keyHex"] == key.hex()
    assert out["dec"] == sample
    assert decrypt_payload(out["enc"], key) == sample


@requires_node
def test_browser_pool_progress_matches_python(tmp_path):
    haul = tmp_path / "haul"
    run_symbiont(SymbiontConfig(out=haul, max_units=1, idle_only=False), once=True)
    unsigned = list((haul / "forays").glob("*/receipts/*.json"))
    assert len(unsigned) == 1

    pool = official_pools()[0]
    units = expand_units(pool["foray"])
    second = shard_id(units[1], pool["foray"])
    private, _ = generate_keypair()
    signed_dir = tmp_path / "signed"
    run_foray(pool["foray"], signed_dir, device="dev-b", signing_key=private, shards=[second])
    signed = list((signed_dir / "receipts").glob("*.json"))
    assert len(signed) == 1

    merged = tmp_path / "merged" / "receipts"
    merged.mkdir(parents=True)
    for source in unsigned + signed:
        (merged / source.name).write_bytes(source.read_bytes())

    expected = pool_progress(tmp_path / "merged")
    assert expected["units"] == 8
    assert expected["done"] == 2
    assert expected["receipts"] == 2

    script = f"""
import fs from 'node:fs';
import path from 'node:path';
const progress = await import({json.dumps(PROGRESS.as_uri())});
const dir = process.env.MYC_DIR;
const catalog = JSON.parse(fs.readFileSync({json.dumps(str(CATALOG))}, 'utf8'));
const entries = fs.readdirSync(dir).sort().map((name) => ({{
  path: `haul/receipts/${{name}}`,
  text: fs.readFileSync(path.join(dir, name), 'utf8'),
}}));
process.stdout.write(JSON.stringify(progress.progressFromEntries(entries, catalog)));
"""
    actual = json.loads(_run_node(script, {"MYC_DIR": str(merged)}))
    assert actual["schema"] == "mycelium-pools@1"
    assert actual["units"] == expected["units"]
    assert actual["done"] == expected["done"]
    assert actual["receipts"] == expected["receipts"]
    assert actual["signed"] == sum(row["signed"] for row in expected["pools"])
    assert actual["signed"] == 1
    assert actual["unsigned"] == 1
    assert actual["left"] == actual["units"] - actual["done"]
    assert [row["id"] for row in actual["pools"]] == [row["id"] for row in expected["pools"]]
    for got, want in zip(actual["pools"], expected["pools"]):
        for key in ("id", "units", "done", "receipts", "signed"):
            assert got[key] == want[key], (got["id"], key)
        assert got["unsigned"] == want["receipts"] - want["signed"]
        assert got["left"] == want["units"] - want["done"]
