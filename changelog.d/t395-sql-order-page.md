### Changed

- An ordered page reads a predicate that is nothing but bounds on the ordering column straight from the SQL tree instead of translating the filter and reading the bounds back out of it, and a tie run of one key is yielded without the sort or the reversal. 100k rows: `ORDER BY price DESC, id ASC LIMIT 10` 85.0 to 55.7 us (1.53x), `LIMIT 10 OFFSET 100` 141.3 to 59.0 us (2.39x), a `BETWEEN` range 73.6 to 42.2 us (1.74x), the same page with no predicate 42.0 to 33.0 us (1.27x), all with identical rows.
