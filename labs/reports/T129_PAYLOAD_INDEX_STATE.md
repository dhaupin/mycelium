# T129 compact payload-index state

T127/T128 persisted and maintained the payload index, but the state was a JSON
object with repeated key strings and nested arrays. T129 replaces the snapshot
writer with a versioned binary columnar state and keeps the JSON reader for
existing snapshots.

## Format

The state starts with `MYPI`, one version byte, and the 32-byte payload
SHA-256. It then stores:

- a varint field count;
- each field name as UTF-8;
- a varint value count;
- each canonical value as a tagged binary value;
- a varint posting count;
- key indexes into the snapshot key array.

Integers use zigzag varints, strings and field names use length-prefixed UTF-8,
and lists/objects encode recursively. Postings refer to key positions rather
than repeating key strings. Existence and ordered views are rebuilt on load;
they are not stored twice.

## Compatibility

`PayloadIndex.to_binary(keys, payload_sha256)` and
`PayloadIndex.from_binary(keys, data, payload_sha256=...)` are the new path.
`to_state` and `from_state` remain the JSON path. `MyceliumKV.load` accepts a
`uint8` `payload_index` array as binary and a string/Unicode array as legacy
JSON. A digest mismatch or malformed state falls back to a lazy rebuild.

## Measurement

`python -m experiments.payload_index_state` writes
`labs/data/payload_index_state.json` for 10,000 records with three fields:

| Encoding | Bytes |
| --- | ---: |
| JSON | 619,379 |
| Binary | 101,465 |
| Saved | 517,914 (83.62%) |

The comparison is before snapshot compression. The receipt also checks that
the restored index has the same stats and candidate set as the source.

## Limits

- The state is still a conservative posting list, not a second copy of the
  payloads.
- The binary state is Python-side; Node builds a read-only index from payloads
  instead of reading the `.npz` state.
- A digest detects a stale state, not an attacker who rewrites both payloads
  and state.
