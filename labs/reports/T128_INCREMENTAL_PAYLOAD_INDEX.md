# T128 incremental payload index maintenance

T127 persisted the payload index but invalidated the whole index on every write.
T128 keeps a loaded index current with per-key postings updates.

## Store hooks

`MyceliumKV._put_array()` and `_delete()` now update `PayloadIndex` directly:

- a new key calls `add(key, payload)`;
- an existing key calls `replace(key, old_payload, new_payload)`;
- a delete calls `remove(key, old_payload)`.

The same path is used by `put`, `put_many`, `write_batch`, updates, deletes,
and WAL replay. If no index is loaded, writes do not build one; the next
filtered query still builds lazily. A flush with a built index writes the
updated state and payload digest.

## Index operations

`PayloadIndex` gains `add`, `replace`, and `remove`:

- canonical postings are added or removed from the per-field maps;
- existence sets are updated with the postings;
- ordered numeric and string entries use `bisect.insort` and `bisect_left`;
- equal values are ordered by key so removal cannot miss a duplicate value.

Removing the last posting for a field removes the empty field map, so
`payload_index_stats()` stays honest after deletes.

## Evidence

`tests/test_payload_index.py` now checks that the live index matches a full
rebuild after:

- a replacement put;
- a delete;
- a payload update;
- a `write_batch` with a put and a delete;
- a writable close and read-only reopen.

The WAL test builds and persists an index, appends a put and a delete, and
checks that replay leaves the loaded index built and correct. The filter index
receipt now records `mutation_updates_index` and `mutation_candidates` instead
of an invalidation check.

## Limits

- There is still one writer per path; incremental updates are not concurrent.
- Ordered postings are lists, so insertion cost grows with the number of
  distinct values in a field.
- T128 keeps the JSON state; T129 replaces it with a binary format.
- T128 is Python-only; T130 adds a Node index for read and write filters.
