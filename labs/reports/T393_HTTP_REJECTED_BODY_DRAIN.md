# T393-HTTP: a rejected write must reach its caller

## Symptom

`windows` failed once on `d86c856` with

```
FAILED tests/test_replication_http.py::test_http_replication_auth_dim_and_guards
E  assert None == 403
   ReplicationError('replication interrupted after key None:
   [WinError 10053] An established connection was aborted by the software in
   your host machine')
```

and passed on rerun. The same commit was green on `02a5806`, the parent, so this
is not a T392 regression; it is a race that the faster tree made easier to hit.

## Cause

`_dispatch` sets `close_connection` when the body was not read, which is what
keeps an unread body from desynchronizing the next keep-alive request. The
rejection itself happens before `_body()`, so `Content-Length` bytes are still
sitting in the socket when the handler finishes. Closing a socket with unread
received bytes sends an RST, and that RST can destroy the `403` the caller is
still reading. Linux usually flushes the written response first, which is why
the test normally passes; Winsock aborts instead, and the client reports
`WinError 10053` with no status at all.

## Fix

`mycelium_ext/connectors/http_api_server.py` gains `_discard_unread_body()`,
called before the close from three places: the `_dispatch` teardown, the
`OPTIONS` body path, and `_reject_method`. It

- accepts only a single `Content-Length` that is ASCII digits,
- skips `0` and anything above `max_body`, where an abrupt close is the only
  thing an abusive caller deserves,
- reads and drops at most that many bytes in 64 KiB chunks,
- bounds the whole drain with `drain_timeout`, 1 s by default, so a caller that
  never finishes its upload cannot hold the worker thread,
- swallows `OSError`/`ValueError` and lets the close happen anyway.

The connection still closes, so the keep-alive invariant documented in
`AGENTS.md` is unchanged: the drain only decides whether the peer can read the
reply first.

## Tests

`tests/test_http_api.py` gains

- `test_rejected_write_drains_its_body_before_closing`: a 512 KiB body to the
  transaction endpoint with a read token, over a client send buffer of 16 KiB,
  so the body only fits if the server keeps reading after the rejection. The
  test then reads to EOF and asserts `403` plus the `42501` code.
- `test_unknown_method_with_a_body_is_drained`: the same shape for `PATCH`,
  asserting `405`.

Both fail on the unpatched handler with `BrokenPipeError` in `sendall`, and pass
with it. The full HTTP neighbourhood is green:
`test_http_api`, `test_replication_http`, `test_http_replicas`,
`test_sqlite_http`, `test_site_security`, `test_postgrest` (71 passed).

## Residual risk

A client that declares a body and never sends it still holds a thread for
`drain_timeout`, which is strictly better than the unbounded read `_body()`
already performs when `--request-timeout` is unset. A body above `max_body`
still gets the abrupt close; that RST is intentional and the caller is rejected
either way.
