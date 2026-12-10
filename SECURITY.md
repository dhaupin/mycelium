# Security

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability.

Use GitHub's private vulnerability reporting on
`https://github.com/dhaupin/mycelium/security/advisories/new`. If that is not
available, contact the maintainer through the repository profile and ask for a
private channel. Include the affected version, a minimal reproduction, and the
impact you believe is possible.

## Supported versions

The current `0.1.x` research preview is supported. Older previews are not
patched; upgrade to the latest commit on `main`.

## Scope

In scope:

- snapshot, delta, and WAL parsing;
- SQL parsing and `pgwire` framing once those crates exist;
- path traversal, symlink, and lock handling in the Python and Node hosts;
- denial of service through unbounded bodies, rows, or frames;
- Pages Functions input validation and KV receipt handling.

Out of scope:

- execution of submitted code, SQL, or shell commands (the design forbids it);
- issues that require a compromised local account or filesystem;
- the public benchmark site's static content unless it exposes data or code
  execution.

## Handling

Maintainers will acknowledge a report, reproduce it, and coordinate a fix and
disclosure date. Please give us a reasonable window before publishing details.
