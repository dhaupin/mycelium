# Julia `/srv` spike

This is the optional second runtime from `labs/PRD_CONNECTORS.md`. It exposes
the same closed EFI surface as the Python sidecar: `/health`, `/call`, and
`/stop`, with a token header and a typed `l2_topk` function. It is not a base
dependency and it never evaluates source text.

```bash
julia --project=srv/julia -e 'using Pkg; Pkg.instantiate()'
MYCELIUM_SRV_TOKEN=secret julia --project=srv/julia srv/julia/bin/main.jl
curl -s http://127.0.0.1:8766/health
curl -s -H 'X-Mycelium-Token: secret' -H 'Content-Type: application/json' \
  -d '{"function":"l2_topk","args":{"query":[0,0],"rows":[[1,0],[0,2]],"k":2}}' \
  http://127.0.0.1:8766/call
```

The test suite is `julia --project=srv/julia srv/julia/test/runtests.jl`. It
checks the same golden vector as the Python `l2_topk` EFI function.
