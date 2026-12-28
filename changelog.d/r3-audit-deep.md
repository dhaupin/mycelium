### Fixed

- SQL parser rejects a missing keyword that was only present as an identifier, and set operations keep duplicate output columns distinct from internal row keys. Missing bind parameters now fail with `42P02` before row evaluation, triggers on temporary tables stay session-local, and schema changes clear the cached SQLite affinity.
- Storage loaders wrap corrupt, deep, non-UTF-8, or unreadable JSON as their documented errors. Failed vector shard creation removes only new files and never flushes a partial manifest.
- HTTP rejects any `Transfer-Encoding` on every routed method. The MySQL wire server decodes unsigned integer parameters correctly, rejects an SSL request with extra bytes and an invalid parameter-bound flag, and clears temporary objects on `COM_RESET_CONNECTION`.
- Edge lane helpers match Python JSON escaping and code-point ordering, use strict JSON content-type checks and string corpus hashes, reject duplicate payload-index entries, decode payload-index text as fatal UTF-8, keep empty-string postings, and validate MYCS4 manifests and codec descriptors.
