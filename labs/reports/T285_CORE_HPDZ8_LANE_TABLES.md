# T285-CORE-HPDZ8 - One kernel table per runtime

Task key: `T285-CORE-HPDZ8`  
Date: 2026-12-20  
Schema: `mycelium-lane-kernel-tables@1`

## Question

Can Python, the CLI, and the lane edge functions share one kernel table and one
validation/hashing path per runtime, without changing any existing lane id,
spec hash, codec byte, default lane, snapshot format, or edge response?

## What changed

- **Python table** (`mycelium/store/lane_spec.py`)
  - `KERNEL_TABLE` maps each kernel to one `KernelSpec`: family, block size,
    codec id, base-bit range, residual-bit range, high-recall flag, default
    residual bits, and optional base codec (`packed-e8`).
  - `KERNEL_NAMES`, `KERNEL_BLOCKS`, `KERNEL_FAMILIES`, `KERNEL_CODECS`,
    `HIGH_RECALL_KERNELS`, `HIGH_RECALL_CODECS`, `RESIDUAL_CODECS`,
    `CODEC_KERNELS`, and `CODEC_CHOICES` are derived views of that table.
  - `validate_kernel_fields()` and its range helpers are the one validation
    path for `LaneSpec`, `lane_block()`, and CLI dimension/default checks.
    `canonical_json()`, `spec_hash()`, `format_lane_id()`, and `lane_block()`
    live with the table, so no caller rebuilds the lane id or SHA-256 input.
  - `mycelium/store/receipt.py` now imports `lane_block`, `RESIDUAL_CODECS`,
    and the default fit/packing from `lane_spec`; its duplicate `_BLOCKS` table,
    validation branches, lane-id formatting, and SHA-256 code are removed.
  - `mycelium/lane_select.py` imports `HIGH_RECALL_KERNELS` from the table.
  - `mycelium/cli.py` imports `CODEC_CHOICES`, `CODEC_KERNELS`,
    `HIGH_RECALL_CODECS`, and `KERNEL_NAMES`; `init` derives its dimension
    multiple and high-recall default residual from the kernel entry, and
    `lane-recommend --kernel` choices come from `KERNEL_NAMES`.
- **JavaScript edge table** (`web/functions/api/lanes/_lane.js`, new)
  - One frozen `KERNEL_TABLE` plus derived views for the edge functions.
  - One shared `validateKernelFields()` path serves both `normalizeSpec()` and
    `parseLaneId()`. Shared helpers own spec/search normalization, canonical
    lane ids, canonical JSON, `sha256Hex()`, and `specHash()`.
  - `validate.js` and `receipts.js` import and re-export these helpers; their
    duplicate `KERNEL_BLOCKS`, policy/rerank sets, `parseLaneId()`,
    `canonicalJson()`, and client/spec/receipt SHA-256 code are removed. The
    new file starts with `_`, so Pages Functions does not route it.
- **Behavior preserved**
  - Existing `d4`, `e8`, `e8-hp`, and `e8-e8` lane ids and spec hashes are
    unchanged, including the default `e8.v1.d64.b8.q6.r5` lane and
    `packed-e8` base receipt (`e8.v1.d8.b8.q6.r0`).
  - The edge validator and receipt store return the same normalized objects
    and receipt ids. The default 56-lane sweep is untouched.

## Audit

Command:

```bash
python experiments/lane_kernel_table_audit.py \
  --output labs/data/lane_kernel_tables_t285_hpdz8.json
```

Result: `passed: true`, 0 mismatches. The audit compares the Python and edge
JavaScript tables and derived views, normalizes 282 valid specs from the full
bit-width matrix (7 base widths x every valid residual width for all four
kernels, plus transform/search/private/default cases), checks all 282 lane ids
and SHA-256 hashes, rejects 106 invalid specs in both runtimes, parses 290
canonical lane ids in both runtimes, and rejects 92 invalid lane ids in both.
The audit also checks that `cli.CODEC_CHOICES`, `cli.HIGH_RECALL_CODECS`,
`cli.KERNEL_NAMES`, `lane_select.HIGH_RECALL_KERNELS`, and
`receipt.RESIDUAL_CODECS` match the shared table.

Pinned high-recall identities:

| lane id | spec hash |
| --- | --- |
| `e8-hp.v1.d64.b8.q6.r10` | `f4aae438088d6d769534014198323a403a013c17d4c119bdef2e1d7b3b7a3b41` |
| `e8-e8.v1.d64.b8.q6.r10` | `0c3274770584f6bbca506f2c6b072d08d23387fd7ae85787e585f2bf3ba93a5f` |

Artifact: `labs/data/lane_kernel_tables_t285_hpdz8.json`

## Checks

- `python -m pytest -q` on the lane/CLI/portable set (`tests/test_lane_kernel_tables.py`,
  `test_lane_spec.py`, `test_lane_receipt.py`, `test_lane_select.py`,
  `test_lane_transform.py`, `test_lane_visibility.py`, `test_lane_catalog.py`,
  `test_lane_worker.py`, `test_lane_submit.py`, `test_browser_receipt.py`,
  `test_lanes.py`, `test_portable_shards.py`, `test_sharded_portable.py`,
  `test_cli.py`): 121 passed, 1 existing fit-saturation warning.
- `node --test tests/lane_edge.test.mjs tests/lane_receipts.test.mjs
  tests/lane_lab.test.mjs tests/codec_shared.test.mjs`: 75 passed.
- `python scripts/check_docs.py`: 301 markdown files, 0 missing local links,
  0 version-drift findings.
- `python scripts/task_ids.py check`: task keys ok (182 rows, max T286; sibling
  tasks included).
- `git diff --check`: clean.

## Limits

- Low-level codec constructor checks in `mycelium/store/packed.py`,
  `codec_hp.py`, and the browser lane module `web/public/js/lane-codec.mjs`
  were left outside this task's owned files; the lane/spec/receipt/CLI/edge
  validation now derives from the one table per runtime.
- This was a local audit; no browser UI or deployment was run.
