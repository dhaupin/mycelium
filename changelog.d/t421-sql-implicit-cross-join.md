### Added

- Implicit cross joins in the `FROM` list. `SELECT ... FROM a, b` and longer chains now parse and join in order; before this, any comma in a `FROM` list was a syntax error, so the commonest way to write a cross join never worked. The change mirrors what `UPDATE ... FROM` and `DELETE ... USING` already did.
- `json_each`, `json_each_text`, and `json_object_keys` as table functions, matching the existing `jsonb_` spellings.

### Fixed

- A comma-joined query no longer projects the `FROM` items in place of the select list; the parser's local for the `FROM` list had shadowed the select list.
