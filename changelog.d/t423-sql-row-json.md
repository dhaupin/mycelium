### Added

- PostgreSQL row JSON: `ROW_TO_JSON` over anonymous rows (`f1`/`f2` names) and over table aliases (`ROW_TO_JSON(d)` uses the column names in declared order), plus `json_build_object`, `json_build_array`, and `json_agg` with `DISTINCT`, aggregate `ORDER BY`, and window frames.
- A bare table alias is a row value, so `SELECT d FROM documents d` prints record text and `ROW_TO_JSON(d)` renders the whole row.

### Fixed

- `array_agg` and the new `json_agg` in a window frame raised `UnboundLocalError` instead of returning the frame's values.
- Nested JSON builders returned quoted text instead of nested JSON.
