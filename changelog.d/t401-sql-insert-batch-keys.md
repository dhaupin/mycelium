### Changed

- A multi-row insert resolves its duplicate-key check once per statement and shares one zero-vector buffer across the batch, so a 100k-row load runs 10% faster through the multi-row lane (119,325 to 131,797 rows/s) with unchanged duplicate detection: a key staged by an earlier statement, a staged delete, and a collision part-way still answer as before.
