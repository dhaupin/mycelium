# T131 snapshot-isolated scans

Live `scan()` is a key cursor over the current store, so writes between pages
can change a multi-page result. T131 adds `MyceliumDB.scan_view()` and
`ScanView`.

## API

```python
view = db.scan_view(prefix="doc-", where={"bucket": 2})
page = view.page(limit=50)
while page.has_more:
    page = view.page(limit=50, after=page.next_after)
```

`scan_view(prefix=None, where=None, reverse=False, include_vectors=False)`
captures:

- the sorted selected keys;
- deep copies of the selected payloads;
- optional copied vectors;
- the prefix and payload predicate applied at creation.

`view.keys` exposes the selected keys. `view.page(limit=100, after=None,
before=None)` uses the same exclusive cursor rules as `scan`, including
reverse order and `before`. `next_after` and `has_more` are unchanged.

The view is in memory and is not a transaction. Its cost is proportional to
the selected payloads and, when requested, vectors. Live `scan()` keeps its
lower-copy behavior for callers that do not need isolation.

## Verification

`tests/test_scan.py` covers:

- a view created before inserts, deletes, and updates; later pages and
  payloads stay at the captured state;
- live scan still sees the new state;
- prefix and `where` filtering at view creation;
- reverse pagination and per-page payload and vector copies.

## Limits

- The view is not persisted and does not survive process restart.
- The view is a copy, not a database snapshot with WAL history.
