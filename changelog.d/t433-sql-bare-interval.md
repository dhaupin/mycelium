### Fixed

- `INTERVAL '90'` and any other bare trailing number now parse as seconds, matching PostgreSQL: `'0'` is `00:00:00`, `'90'` is `00:01:30`, and `'1 day 3'` is `1 day 00:00:03`. A trailing word that is not a unit still raises `22007`.
