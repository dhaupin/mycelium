### Changed

- A point `UPDATE ... WHERE primary_key = <typed value>` now resolves its row from the storage key instead of walking the predicate conjuncts and re-checking a match the key already proved. 100k rows: 50.36 to 37.87 us per in-transaction update (1.33x) with identical rows; coercing, composite, qualified, and wider predicates keep the general path.
