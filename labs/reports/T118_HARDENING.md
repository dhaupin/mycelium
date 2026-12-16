# Format and API hardening (T118)

Status: pass. The portable readers fail closed on malformed bytes, and the JSON
HTTP API rejects bad bodies, oversized requests, and out-of-scope writes with a
typed `400`/`401`/`403` instead of a `500`.

## Format negative corpus

`tests/test_format_hardening.py` builds a real 8D database, exports `MYCS3` and
`MYCS4`, writes a `MYCD3` journal, and then mutates or truncates each artifact.

| Format | Cases | Result |
| --- | --- | --- |
| `MYCS3` | bad magic, truncation, checksum, trailing bytes, invalid JSON, non-object manifest, unknown codec, zero dim, negative count, short keys, duplicate keys, bad payloads, short codes | all `ValueError` |
| `MYCS3` zlib | 40 seeded corruptions of the compressed manifest with the outer checksum recomputed | all `ValueError` |
| `MYCS4` | bad magic, truncation, header CRC, trailing bytes, unknown codec, zero dim, bad descriptor id/digest/version, descriptor/manifest dim mismatch, duplicate keys | all `ValueError` |
| `MYCD3` | bad magic, truncated header/key/vector, unknown op, bad CRC, bad UTF-8 key, bad JSON payload | all `ValueError` |

The zlib case is the one that changed production behavior: a corrupt
compressed manifest used to leak `zlib.error`; `mycelium/portable.py` now wraps
it as `ValueError("mycelium portable snapshot manifest is not valid zlib")`.

## Deterministic fuzz

Three seeded runs, 120 mutations each, seed `20261212`:

| Format | Mutations | Outcome |
| --- | ---: | --- |
| `MYCS3` | 120 | `ValueError` or a valid snapshot; no other exception |
| `MYCS4` | 120 | `ValueError` or a valid snapshot; no other exception |
| `MYCD3` | 120 | `ValueError` or a valid journal; no other exception |

Each mutation flips one to four random bits. The test fails if a reader leaks
`struct.error`, `zlib.error`, `UnicodeDecodeError`, `IndexError`, or any other
non-`ValueError` exception.

## Validation added

- `MYCS1`-`MYCS3` manifest: `dim` positive int, `count` non-negative int,
  `keys` length and string type, unique keys, `payloads` list and length,
  `code_nbytes` positive int, and codes length when known.
- `MYCS4` manifest: version `4`, `dim`/`count`/`code_nbytes` ranges, content
  hash, unique decoded keys, and codes length.
- Node `parseMycs4()`: the same range checks, unique keys, codec id, and codec
  descriptor validation.
- HTTP `_body()`: integer and non-negative `Content-Length`, body cap, exact
  read length, object-only JSON.
- HTTP limits: `k`, `limit`, `max_rows`, and transaction operations cap at
  `1000`; boolean query parameters reject unknown values.

## API negative tests

`tests/test_http_api.py` now covers:

- `Content-Length: -1` and `Content-Length: abc` return `400`;
- a body above `max_body` returns `400`;
- a 1001-operation transaction returns `400`;
- a read-only database and a read-scope token return `403` for transactions;
- `max_rows`, `k`, and page `limit` above the cap return `400`;
- `vectors=maybe` returns `400`;
- `max_body=-1`, `max_body=True`, and an unknown API-key scope are rejected at
  construction.

## Suites

```bash
python -m pytest -q
node --test tests/*.test.mjs
python -m experiments.conformance
```

Result: 759 Python passed, 9 skipped; 238 Node passed; conformance parity
123/123. The committed `labs/reports/conformance_phase0.json` was regenerated
for the normalized zlib error message.

## Remaining gaps

- At T118 there was no HTTP request timeout; the server later added
  `--request-timeout` socket-read timeouts.
- No TLS or chunked transfer support; use a reverse proxy.
- The API still serves one collection per process.
- `MYCS4` `read_record()` validates the manifest and index bounds, but does not
  re-verify every section CRC unless the caller asks for it.

> **Update 2026-12-16:** `--request-timeout`, read-only replicas, queue and
> connection metrics, scoped API keys, and the PostgREST read slice later
> landed; see `docs/HTTP_API.md` and `docs/SERVICE.md`. TLS, streaming, and the
> one-collection-per-process limit remain current.
