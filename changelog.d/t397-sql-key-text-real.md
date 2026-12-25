### Fixed

- A quoted real literal compared with an INTEGER key now reaches the row: `WHERE id = '2.0'` looks up key 2 instead of the impossible key text `2.0`, matching SQLite's numeric affinity on both the read and the write path.
