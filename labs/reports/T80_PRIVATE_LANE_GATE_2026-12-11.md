# T80 private-lane gate break hunt

Date: 2026-12-11
Agent: `mycelium-break-hunter`
Branch: `hunter/private-lane-gate`
Surface: the T80 private-lane release gate and `lane_visibility` propagation.

Environment: Linux, Python 3.13.5, Node v24.22.3, NumPy 2.5.5.
All data in temporary directories.

## Hypothesis

The private-lane gate is supposed to fail closed: a private lane reads, writes,
backs up, and restores locally, but `export_portable`/`export_snapshot` refuses
unless the caller passes `release_lane=True`, and a release never rewrites the
source. The adversarial question: can any other public path publish a private
lane, or persist a public scope into the source?

Two hypotheses were tested on one bounded surface:

1. **H1** — a reopen option can silently re-scope a private database to public
   and then export it without `release_lane=True`, persisting the release.
2. **H2** — a non-canonical `lane_visibility` accepted at creation is persisted
   verbatim, so the sharded manifest and the shards disagree and the database
   can never be reopened.

## Result: both are real

### H1 — `MyceliumKV.load(..., lane_visibility=...)` overrides a stored scope

`MyceliumKV.load` built its option dict from the snapshot meta and then applied
`options.update(overrides)`. A caller-supplied `lane_visibility` therefore
overrode the stored value. `MyceliumDB.open` forwards arbitrary options to
`load`, so:

```python
with MyceliumDB.open(path, dim=8, lane_visibility="private") as db:
    db.put("a", vector)

with MyceliumDB.open(path, lane_visibility="public") as db:   # no release_lane
    db.export_portable(out)                                   # succeeds
```

Before the fix the second open reported `lane_visibility: public`, the export
succeeded with no `release_lane=True`, and closing the handle wrote `public`
back into the source snapshot. This is a gate bypass and a silent rewrite of the
publication state; it also contradicts `docs/DB.md` ("`export_portable()`
requires `release_lane=True`") and the working rule "never silently rewrite an
existing collection's lane". The same override reaches `restore` and
`import_portable` through their `**options` handoff.

Reproduction: `/tmp` script equivalent to the snippet above; the source flips
from `private` to `public` on disk.

### H2 — `ShardedDB` persists `lane_visibility` without normalizing it

`MyceliumKV` normalizes visibility (`normalize_visibility` accepts case and
whitespace variants). `ShardedDB` stored the raw value in `_storage` and in
`self.lane_visibility`, so the shards held the canonical `private` while the
manifest held the raw string. On reopen, `_check_storage` compared the two and
raised:

```text
ShardedDB(root, dim=8, shards=2, compact=True, lane_visibility="PRIVATE")
# stats() reports 'PRIVATE'; reopen -> ValueError: shard lane visibility
# does not match manifest
```

The same happens for `"Private"` and `" private "`. The database is written but
cannot be reopened without hand-editing `manifest.json`. The gate itself still
held (the shards normalize, so export fails closed), so this is a durability /
consistency bug, not a leak.

## Attack matrix (observed)

| Path | Result |
| --- | --- |
| `MyceliumDB.export_portable` private, no release | blocked, `ValueError("... is private ...")` |
| `MyceliumDB.export_portable` private, `release_lane=True` | public `MYCS3`, source stays private |
| `MyceliumDB.open(private, lane_visibility="public")` then export | **leak before fix**, blocked after fix |
| `MyceliumKV.load(private, lane_visibility="public")` | **silently re-scoped before fix**, raises after fix |
| CLI `export` private, no `--release-lane` | exit 2, no output file |
| CLI `export` private, `--release-lane` | public manifest, source unchanged |
| `ShardedDB.export_portable` private, no release | blocked |
| `ShardedDB.export_portable` private, release | every shard public, top manifest public, `storage.lane_visibility` still private, local shards stay private |
| `ShardedDB(..., lane_visibility="PRIVATE")` | **unopenable before fix**, normalized after fix |
| Tampered `MYCS3` visibility, checksum not recomputed | rejected by Python and Node (SHA-256) |
| Tampered `MYCS3` visibility, checksum recomputed | accepted (checksum is integrity, not authenticity; owner-controlled file) |
| Tampered shard `manifest.json` visibility | rejected: Python `shard lane visibility does not match manifest`; Node `shard lane visibility mismatch` |
| Shard manifest missing `lane_visibility`, shards public | accepted as public (documented default) |
| `backup` / `restore` of a private DB | raw copy, stays private |
| `import_portable` of a private portable | stays private, re-export still blocked |
| `open_portable(private).store.save(...)` | stays private, re-export blocked |
| `succession.export_portable` on a private generation | delegates to the gated export, blocked |
| Node `MyceliumSnapshot.create(...).save(...)` | no `lane_visibility` field; Python reads it as public (Node has no private lanes) |
| Node `load(private).save(...)` | preserves `private` |

## Classification

- H1: `security` / gate bypass plus silent publication-state rewrite. Severity
  **medium** (needs a caller to pass the option, but it is a plausible
  constructor-shaped call and it persists the release).
- H2: `bug` / durability. Severity **medium** (writable but unopenable).

## Fix and tests

- `mycelium/store/kv.py`: `load` pops `lane_visibility` out of the overrides and
  refuses a value that differs from the stored scope. A matching value is a
  harmless no-op. The error points at `release_lane=True` on export.
- `mycelium/store/sharding.py`: normalize `lane_visibility` in the local create
  path, the local reload path, and `load_portable`. Invalid values now fail
  closed at creation instead of producing an unopenable directory.
- `tests/test_lane_visibility.py`:
  `test_open_cannot_override_a_private_lane_to_public` and
  `test_sharded_visibility_is_normalized`.
- `docs/DB.md`: visibility is fixed at creation; reopen cannot re-scope.

No safety or durability check was weakened; both changes make the gate stricter.

## Suites

- `python -m pytest -q`: 561 passed, 9 skipped.
- `node --test tests/*.test.mjs`: 198 passed.
- `python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py`:
  27 passed.
- `python -m examples.quickstart`: ok.

## NEXT

`ShardedDB.__init__` loads shard snapshots with `MyceliumKV.load(path)` and the
default `repair_wal=True` even when `readonly=True`, so opening a read-only
sharded database can truncate a torn shard WAL. That breaks the T50 read-only
contract and is a separate durability surface worth a dedicated hunt.
