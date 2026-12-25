### Changed

- Add the `fixed-128-lg` profile (128D, 512 fit vectors, 128 held-out queries) so a 128D recall claim can rest on more than 24 queries. The shared SplitMix32 generator pins hash `74acfcd3...` in Python and the browser builder.

### Fixed

- Every named corpus profile now asserts its pinned hash in `build_profile`, and drift raises `ProfileHashMismatch` instead of silently returning a new digest.
