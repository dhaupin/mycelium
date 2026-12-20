# T284 WASM execution and high-recall conformance

Schema: `mycelium-wasm-conformance@1`

Task key: `T284-CORE-0G15F`

Generated: 2026-12-20

## Question

Can the WASM exports be executed by a test instead of only compiled, and can
the cross-runtime conformance harness cover both high-recall codecs while the
existing lanes, defaults, codec bytes, and snapshot formats stay unchanged?

## Behavior

- `experiments/rust_wasm_check.mjs` now builds a receipt from real WASM calls.
  It loads the `wasm32-unknown-unknown` artifact generated with
  `--no-default-features --features wasm,format` and calls:
  - `WasmD4`, `WasmE8`, `WasmE8HP`, `WasmE8E8`, and `WasmE8Base` encode/decode
    methods on the conformance corpus, base-E8 fixture, and both high-recall
    golden fixtures;
  - free functions `encode_d4`/`decode_d4`, `encode_e8`/`decode_e8`,
    `encode_e8_base`/`decode_e8_base`, `encode_e8_hp`/`decode_e8_hp`, and
    `encode_e8_e8`/`decode_e8_e8`;
  - format helpers `crc32`, `snapshot_code_nbytes`, and `delta_record_count`.
  It checks exact golden encode bytes, float32 golden decode bytes, float64
  parity between struct and free-function decodes, golden `codes_sha256` and
  `decoded_sha256` for all conformance lanes, round-trips on non-golden 64D
  vectors, and rejected NaN inputs, short codes, and invalid manifests.
- `.github/workflows/test.yml` keeps the existing compile check and adds a
  `wasm,format` build, a pinned wasm-bindgen 0.2.130 CLI install, and execution
  of both `node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm` and
  `MYCELIUM_WASM_DIR=/tmp/mycelium_wasm node --test tests/wasm_high_recall.test.mjs`
  in the Rust job.
- `experiments/conformance/generate.py` adds `e8_hp_6_10`
  (`e8-hp.v1.d64.b8.q6.r10`, 133 B) and `e8_e8_6_10`
  (`e8-e8.v1.d64.b8.q6.r10`, 134 B) to the frozen golden corpus. Existing
  golden snapshot and delta bytes are unchanged.
- `experiments/conformance/corpus.py` resolves manifests through
  `codec_from_metadata` and refits through the codec registry, so the Python
  probe handles both high-recall codecs without a codec-specific branch.
- `experiments/conformance/node_probe.js` maps manifest codecs to `d4`, `e8`,
  `e8-hp`, or `e8-e8` before deriving the lane id.
- `experiments/conformance/browser_probe.mjs` uses the browser module's
  `e8HPCodecFromManifest`/`e8E8CodecFromManifest` parsers and
  `encodeE8HP`/`decodeE8HP`/`encodeE8E8`/`decodeE8E8` helpers for the opt-in
  lanes and fails closed on unknown codecs.
- `tests/test_format_freeze.py` pins both high-recall lane ids and spec hashes:
  `e8-hp.v1.d64.b8.q6.r10` ->
  `f4aae438088d6d769534014198323a403a013c17d4c119bdef2e1d7b3b7a3b41`, and
  `e8-e8.v1.d64.b8.q6.r10` ->
  `0c3274770584f6bbca506f2c6b072d08d23387fd7ae85787e585f2bf3ba93a5f`.
- `tests/wasm_high_recall.test.mjs` calls the WASM execution check from Node
  when `MYCELIUM_WASM_DIR` is set; `tests/test_wasm_high_recall.py` guards the
  export coverage, CI wiring, and golden fixture pins, and executes the script
  when the env var is set. `tests/test_conformance.py` adds explicit
  high-recall lane and cross-runtime assertions.
- Docs updated: `experiments/conformance/README.md`, `docs/NATIVE.md`, and
  `docs/CODECS.md`.

## Measurement

Local WASM build: `wasm32-unknown-unknown`, features `wasm,format`,
wasm-bindgen 0.2.130, Node v24.22.1. Full receipt:
`labs/data/wasm_conformance_t284_0g15f.json`.

| surface | result |
| --- | ---: |
| conformance lanes executed through WASM | 5 |
| conformance vectors | 30 |
| high-recall golden cases | 18 (9 HP + 9 E8-E8) |
| high-recall golden vectors | 36 |
| base-E8 fixture cases | 3 |
| non-golden round-trips | 2 |
| struct API calls | 208 |
| free-function calls | 148 |
| error-path calls | 22 |
| format helper calls | 7 |

The two 64D 6+10 round-trips produced 133 B / 134 B codes with MSE `3.177e-7`
and `5.688e-7`. Error checks rejected NaN encode inputs, truncated codes, and a
manifest with `residual_bits = 17` through both the struct and free-function
paths.

Cross-runtime conformance after adding both high-recall lanes:

| lane | codec | bytes | snapshot sha256 | codes sha256 | decoded sha256 |
| --- | --- | ---: | --- | --- | --- |
| `e8_hp_6_10` | `packed-residual-e8-hp` | 133 | `6f7e15edb15e...` | `f91caf0f235f...` | `d951bb8cea3e...` |
| `e8_e8_6_10` | `packed-residual-e8-e8` | 134 | `38858ac4f011...` | `bbbf3da2c7bf...` | `82c1139dddf9...` |

Python, Node, and browser lane receipts agree on lane ids, code bytes, decoded
bytes, and top-k: verdict `parity`, `185/185` checks passed. Golden files total
`32,457` bytes, under the 64 KiB test bound. Full hashes are in
`labs/reports/conformance_phase0.json` and the task receipt.

## Checks

- `cargo build --target wasm32-unknown-unknown --no-default-features --features wasm,format`: passed.
- `wasm-bindgen --target nodejs --out-dir /tmp/mycelium_wasm_fmt ...`: passed.
- `node experiments/rust_wasm_check.mjs /tmp/mycelium_wasm_fmt`: passed (208 struct calls, 148 free-function calls, 22 error-path calls).
- `MYCELIUM_WASM_DIR=/tmp/mycelium_wasm_fmt node --test tests/wasm_high_recall.test.mjs`: 1 passed.
- `MYCELIUM_WASM_DIR=/tmp/mycelium_wasm_fmt python3 -m pytest -q tests/test_wasm_high_recall.py`: 4 passed.
- `python3 -m experiments.conformance`: verdict parity, 185/185 checks.
- `python3 -m pytest -q tests/test_conformance.py tests/test_format_freeze.py tests/test_wasm_high_recall.py`: 35 passed, 1 skipped (the env-gated execution test; it passed when `MYCELIUM_WASM_DIR` was set).
- `cargo fmt --all --check`: passed.
- `cargo clippy --workspace --all-targets -- -D warnings`: passed.
- `cargo test --workspace`: passed, including all 8 Rust `parity.rs` tests and the conformance-lanes test over the expanded corpus.
- `python3 scripts/check_docs.py`: 301 markdown files, 0 missing links, 0 release-version drift.
- `git diff --check`: clean.

## Limits

- The full Python and Node suites were not run here; the focused conformance,
  freeze, and WASM tests plus all Rust tests were run. Main integration runs
  the full suites.
- No rendered browser was opened. `browser_probe.mjs` exercises the committed
  browser module `web/public/js/lane-codec.mjs` in Node, which is the existing
  conformance harness pattern.
- The GitHub Actions workflow was edited and the equivalent commands were run
  locally, but the GitHub CI job itself was not observed from this worktree.
