### Fixed

- The release-lanes page links to `/mycelium/publishing` again; the trailing slash pointed at a directory the docs build never emits, and it failed the strict docs deploy on every push.
- `scripts/check_docs.py` now resolves a trailing-slash docs link only against a directory permalink, so that class of broken link fails the local gate instead of the deploy.
