# Julia `/srv` spike

This is the optional second runtime from `labs/PRD_CONNECTORS.md`. It exposes
the `/health`, `/call`, and `/stop` routes from `srv/CONTRACT.md`, with a token
header and typed `echo` and `l2_topk` functions. It is not a base dependency
and it never evaluates source text. When `MYCELIUM_SRV_TOKEN` is set, every
route, including `/health`, requires the token.

```bash
julia --project=srv/julia -e 'using Pkg; Pkg.instantiate()'
MYCELIUM_SRV_TOKEN=secret julia --project=srv/julia srv/julia/bin/main.jl
curl -s -H 'X-Mycelium-Token: secret' http://127.0.0.1:8766/health
curl -s -H 'X-Mycelium-Token: secret' -H 'Content-Type: application/json' \
  -d '{"function":"l2_topk","args":{"query":[0,0],"rows":[[1,0],[0,2]],"k":2}}' \
  http://127.0.0.1:8766/call
```

The test suite is `julia --project=srv/julia srv/julia/test/runtests.jl`. It
checks the same golden vector as the Python `l2_topk` EFI function.
