# Branches and time travel

A branch is a named, immutable copy of one flushed Mycelium snapshot. It carries
a small manifest with its parent, creation time, SHA-256, record count,
dimension, and lane. Branching does not change the source database, and a
branch never shares mutable state with the working database.

This is local time travel: one writer, no merge, no remote, no concurrent branch
writer.

## Python

```python
from mycelium import MyceliumDB

db = MyceliumDB.open("./corpus.npz")
db.put("doc-1", vector, {"title": "first"})

main = db.branch("main", "before the experiment")
db.put("doc-2", vector2, {"title": "second"})
feature = db.branch("feature", "experiment")

print([entry["name"] for entry in db.branch_store().list()])
print([entry["name"] for entry in db.branch_store().log("feature")])
# ['feature', 'main']

restored = db.branch_store().checkout("main", "./corpus-main.npz")
print(len(restored))  # 1
restored.close()
```

`db.branch(name)` flushes the database, writes
`<db>.branches/branches/<name>/snapshot.myc`, and writes `branch.json`. The
first branch becomes `HEAD`; later branches record the current `HEAD` as their
parent unless `parent=` is explicit. `checkout(name, target)` restores the
branch snapshot into a new writable database and moves `HEAD` to that branch.
The target must not exist unless `overwrite=True`.

The branch root defaults to `<database path>.branches`. Pass `root=` to place
it elsewhere.

## CLI

```bash
mycelium branch ./corpus.npz main --message "before experiment"
mycelium branches ./corpus.npz --json
mycelium branch-log ./corpus.npz feature --json
mycelium branch-checkout ./corpus.npz main ./corpus-main.npz
mycelium branch-delete ./corpus.npz old --force
mycelium branch-gc ./corpus.npz --keep 10
```

`branch-gc` keeps the newest `--keep` branches and always keeps `HEAD`. It
deletes only the branch directory; the working database is never touched.

## Layout

```text
corpus.npz.branches/
  HEAD
  branches/
    main/
      branch.json
      snapshot.myc
    feature/
      branch.json
      snapshot.myc
```

`branch.json`:

```json
{
  "format": "mycelium-branch@1",
  "name": "feature",
  "parent": "main",
  "created": "2026-12-13T12:00:00+00:00",
  "snapshot": "snapshot.myc",
  "sha256": "...",
  "bytes": 12345,
  "count": 42,
  "dim": 64,
  "lane": {"lane_id": "e8.v1.d64.b8.q6.r5", "spec_hash": "..."},
  "message": "experiment"
}
```

Branch creation writes to a temporary directory and renames it into place. A
read verifies the snapshot SHA-256 before returning the manifest. A tampered or
missing snapshot fails closed.

## Limits

- A read-only handle can branch only when its WAL is empty.
- Branch snapshots are local `.myc` files, not portable `MYCS3`/`MYCS4`
  snapshots. Export the working database when you need a portable artifact.
- There is no merge or automatic conflict resolution. Create a new database
  from the branch you want and continue there.
- Branch retention is explicit. Nothing is deleted until `branch-delete` or
  `branch-gc`.
