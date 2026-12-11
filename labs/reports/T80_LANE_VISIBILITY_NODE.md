# T80 Node lane visibility parity

The lane scope is public or private. Python normalizes the value in
`mycelium.store.lane_scope.normalize_visibility` (missing means public, trim,
lowercase, only `public`/`private`). This lane checks that the Node reader and
CLI expose the same scope.

## Already correct

- `MyceliumSnapshot.load` kept the raw `manifest.lane_visibility` and `save`
  spread it back into the manifest, so an existing value survived add, append,
  delete, and save.
- `ShardedSnapshot.load` failed closed when a shard `MYCS3` visibility differed
  from the top-level manifest.

## Changed

- `integrations/vant/lib/mycelium-snapshot.js` normalizes
  `manifest.lane_visibility` into `snapshot.lane_visibility` and writes the
  normalized value back to the manifest. An unknown value throws
  `lane visibility must be one of ['private', 'public'], not ...`. Node-created
  snapshots now declare `lane_visibility: "public"`.
- `integrations/vant/lib/sharded-snapshot.js` normalizes the declared and
  per-shard visibility through the same helper before comparing, and exposes
  the normalized scope as `lane_visibility`.
- `integrations/vant/bin/mycelium-db.js` reports `lane_visibility` in
  `inspect` and `inspect-shards` JSON, in the `inspect` text output, and in the
  `inspect-shards` text output. Per-shard JSON and text also carry the scope.
- `tests/db_cli_node.test.mjs` now asserts the field in the existing
  `inspect-shards` checks and the new `visibility=` suffix on the shard line.

## Fixture

`python -m experiments.lane_visibility_node_fixture` writes
`labs/data/lane_visibility_node`:

- `public.mycs` and `private.mycs` (4 records, d16, packed-residual-e8);
- `shards/` as Python exports it (top-level public, storage private, shards
  public);
- `shards-private/` with a consistent private scope;
- `fixture.json` with the expected scope, count, codec, and SHA-256.

Python's export gate refuses to write a private portable snapshot, so the
private fixtures are Python exports re-tagged to private with a recomputed
SHA-256. They model a local private lane, not a bypass of `release_lane`.

## Result

```bash
python -m experiments.lane_visibility_node_fixture
node --test tests/*.test.mjs
python -m pytest -q
python3 integrations/vant/srv/mycelium-sidecar/test_mycelium_sidecar.py
```

Node: 210 pass. Python: 559 pass, 9 skipped. Sidecar: 27 pass. The public,
private, private-shard, invalid-value, save-preservation, and shard-mismatch
cases all agree with Python.
