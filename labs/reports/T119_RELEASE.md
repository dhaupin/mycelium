# 0.2.0 release (T119)

Status: **blocked on registry trusted-publisher settings**. The tag is pushed and
the release lane ran. Native PyPI and crates.io are live at 0.2.0; pure PyPI and
npm rejected the OIDC upload.

## Release identity

| Item | Value |
| --- | --- |
| Version | `0.2.0` |
| Tag | `v0.2.0` (annotated) |
| Release commit | `74b6e3131de8684a1c4cabc47fbd4ecfccf66b52` |
| Tag object | `573fbc3d35ff04d5668e2250ee944e874b9cf8f3` |
| Release run | `48934572916` |
| Dry run | `48934381562` (green) |

The tag is immutable. Do not force-push or move it. After the registry settings
are fixed, rerun the failed jobs on the same run.

## Job result

| Job | Result | Registry state |
| --- | --- | --- |
| `validate` | success | version and tag agree |
| `python-dist` | success | sdist and wheel built, `twine check` passed |
| `native-wheels` (Linux/macOS/Windows) | success | all three wheels built and installed |
| `publish-native` | success | PyPI `mycelium-db-native` 0.2.0, all three wheels |
| `publish-crate` | success | crates.io `mycelium-db` 0.2.0 |
| `publish-python` | **failure** | PyPI `mycelium-db` still 0.1.0 |
| `npm-publish` | **failure** | npm `mycelium-db` still 0.1.0 |

`scripts/check_published.py` after the run:

```text
npm        mycelium-db          0.1.0        MISMATCH
PyPI       mycelium-db          0.1.0        MISMATCH
PyPI       mycelium-db-native   0.2.0        ok
crates.io  mycelium-db          0.2.0        ok
```

## Failure 1: PyPI pure-Python

```text
403 Invalid API Token: OIDC scoped token is not valid for project
'mycelium-db', project-scoped token is not valid for project: 'mycelium-db'
```

The token exchange and Sigstore attestation succeeded; PyPI rejected the token
for this project. PyPI mints a short-lived token scoped to every project whose
Trusted Publisher matches the OIDC claims. A `403` for `mycelium-db` therefore
means that project has no matching publisher, not that the workflow is broken.
The native project accepted the same lane, so the workflow, environment, and
OIDC plumbing work.

Required settings on PyPI for `mycelium-db`:

| Field | Value |
| --- | --- |
| Owner | `dhaupin` |
| Repository | `mycelium` |
| Workflow | `release.yml` |
| Environment | `pypi` |

Manage it at
<https://pypi.org/manage/project/mycelium-db/settings/publishing/>. Compare it
with `mycelium-db-native`, which is already working. The workflow name is the
file name (`release.yml`), not the display name (`release`).

## Failure 2: npm

```text
npm error code E404
npm error 404 Not Found - PUT https://registry.npmjs.org/mycelium-db - Not found
npm error 404 The requested resource 'mycelium-db@0.2.0' could not be found
or you do not have permission to access it.
```

npm signed a provenance statement, so the GitHub OIDC token was accepted by
Sigstore. The registry did not map it to a publish grant. The package is owned
by `dhaupin`, but the trusted relationship is missing or points at different
claims.

Required trusted publisher for npm `mycelium-db`:

```bash
# after npm login as the package owner
npm trust github mycelium-db \
  --file release.yml \
  --repo dhaupin/mycelium \
  --env npm \
  --allow-publish
npm trust list mycelium-db
```

The matching settings are repository `dhaupin/mycelium`, workflow
`release.yml`, environment `npm`. Manage the package at
<https://www.npmjs.com/package/mycelium-db/access> or with `npm trust`.

## Rerun after the fix

Do not create a second tag. Rerun only the failed jobs:

```bash
gh run rerun 48934572916 --failed
gh run watch 48934572916 --exit-status
python scripts/check_published.py
```

The lane is idempotent: native PyPI uses `skip-existing`, and crates.io and npm
check whether the version already exists before publishing.

## What is already verified

- `v0.2.0` tag matches every version surface (`scripts/check_release.py --tag
  v0.2.0`).
- PyPI `mycelium-db-native` 0.2.0 has three wheels and a PyPI integrity
  provenance bundle. Example:
  `https://pypi.org/integrity/mycelium-db-native/0.2.0/mycelium_db_native-0.2.0-cp311-abi3-manylinux2014_x86_64.manylinux_2_17_x86_64.whl/provenance`
- crates.io `mycelium-db` 0.2.0 is live.
- The release dry run built and installed all three native wheels and skipped
  every publish job.

## Local gates before the tag

- 759 Python passed, 9 skipped.
- 238 Node passed.
- Sidecar 27 passed.
- Conformance 123/123.
- Docs links clean; `git diff --check` clean.
- `scripts/check_published.py --expected 0.1.0` was green before the bump.
