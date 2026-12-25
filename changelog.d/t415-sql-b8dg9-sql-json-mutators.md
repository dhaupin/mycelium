### Added

- MySQL `JSON_SET`, `JSON_REMOVE`, and `JSON_KEYS` on a shared path walker (`mycelium_ext/adapters/sql/jsonpath.py`), which is the module a PostgreSQL `JSONB_SET` will reuse. A mutator only touches paths that exist, as MySQL does, refuses a wildcard with `42000`, and returns a new document instead of mutating its input.

### Fixed

- `JSON_LENGTH` returned `NULL` for a one-argument object or array; it now counts keys or elements, and still accepts an optional path.
