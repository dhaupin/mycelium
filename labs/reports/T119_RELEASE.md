# 0.2.0 release (T119)

Status: **released**. All four public projects publish 0.2.0. The first run
failed pure PyPI and npm because their trusted publishers were not active; after
the settings were fixed, rerunning the failed jobs published both.

## Release identity

| Item | Value |
| --- | --- |
| Version | `0.2.0` |
| Tag | `v0.2.0` (annotated) |
| Release commit | `74b6e3131de8684a1c4cabc47fbd4ecfccf66b52` |
| Release run | `48934572916` (green after rerun) |
| Dry run | `48934381562` (green) |

The tag is immutable. Do not force-push or move it.

## Registry result

```text
registry   project              published    status
npm        mycelium-db          0.2.0        ok
PyPI       mycelium-db          0.2.0        ok
PyPI       mycelium-db-native   0.2.0        ok
crates.io  mycelium-db          0.2.0        ok

all registries publish 0.2.0
```

`python scripts/check_published.py` exits 0 with this table.

## Job result

| Job | Result | Output |
| --- | --- | --- |
| `validate` | success | version and tag agree |
| `python-dist` | success | sdist and wheel built, `twine check` passed |
| `native-wheels` (Linux/macOS/Windows) | success | all three wheels built and installed |
| `publish-python` | success | PyPI `mycelium-db` 0.2.0 |
| `publish-native` | success | PyPI `mycelium-db-native` 0.2.0, three wheels |
| `publish-crate` | success | crates.io `mycelium-db` 0.2.0 |
| `npm-publish` | success | npm `mycelium-db` 0.2.0 |

## Provenance

- npm `mycelium-db@0.2.0` has a SLSA provenance attestation:
  `https://registry.npmjs.org/-/npm/v1/attestations/mycelium-db@0.2.0`.
- PyPI `mycelium-db` 0.2.0 has integrity bundles for the wheel and sdist:
  `https://pypi.org/integrity/mycelium-db/0.2.0/mycelium_db-0.2.0-py3-none-any.whl/provenance`
  and the matching `.tar.gz` endpoint.
- PyPI `mycelium-db-native` 0.2.0 has integrity bundles for all three wheels.
  Example:
  `https://pypi.org/integrity/mycelium-db-native/0.2.0/mycelium_db_native-0.2.0-cp311-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl/provenance`.
- crates.io `mycelium-db` 0.2.0 was published through
  `rust-lang/crates-io-auth-action` with the `crates-io` environment; the crate
  requires trusted publishing.

## First attempt and fix

The first run published native PyPI and crates.io, then failed:

- PyPI pure Python: `403 Invalid API Token: OIDC scoped token is not valid for
  project 'mycelium-db'`.
- npm: `404 Not Found - PUT https://registry.npmjs.org/mycelium-db`.

Both were missing/mismatched trusted publishers for `mycelium-db`. The native
project and crates.io proved the OIDC lane itself worked. The settings were
fixed, then:

```bash
gh run rerun 48934572916 --failed
gh run watch 48934572916 --exit-status
python scripts/check_published.py
```

The rerun published pure PyPI and npm. npm reported "being processed" and the
version became visible about two minutes later.

## Local gates before the tag

- 759 Python passed, 9 skipped.
- 238 Node passed.
- Sidecar 27 passed.
- Conformance 123/123.
- Docs links clean; `git diff --check` clean.
- `scripts/check_published.py --expected 0.1.0` was green before the bump.
