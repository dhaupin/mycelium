### Fixed

- A text literal or parameter compared with an unqualified key column now compares under the affinity the column actually declares. The default `documents` table's untyped `id` used to make every bare `id` look ambiguous, which dropped the affinity and compared an INTEGER key with text by storage class, so `WHERE id = '2'` matched nothing on SQLite. A declared affinity now wins over an implicit one and two declared affinities that disagree stay ambiguous; `id = '2'`, `id IN ('10')`, `id > '1'`, and `UPDATE ... WHERE id = '2'` all resolve, while `id = 'abc'` still matches nothing.
