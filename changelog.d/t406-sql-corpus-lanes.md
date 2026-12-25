### Added

- Corpus cases carry an optional `lane`: `semantics` (the default) means every engine lane must answer identically, while `execution` marks a case that pins a plan or scan shape another engine may choose differently. The loader rejects any other value, the case receipt reports both counts, and the eight `EXPLAIN` cases are now tagged `execution`.
