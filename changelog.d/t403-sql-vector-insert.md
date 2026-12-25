### Changed

- A multi-row insert converts its vector column once per statement instead of once per row: one `np.asarray` over the whole batch, one dimension check, one finiteness pass. A 100k-row load with 64-dimensional vectors runs 9.5% faster through the multi-row lane (67,254 to 73,656 rows/s), and a value that is not a plain list of numbers still falls back to the per-row parser so the error code and message are unchanged.
