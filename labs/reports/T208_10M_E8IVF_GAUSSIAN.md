# T208 - 10M E8-IVF probe on Gaussian data

Date: 2026-12-16
Scope: one 4-core, 15.6 GB sandbox; 10M synthetic 64D Gaussian vectors; eight
compact key-hash shards; `e8ivf`, `nlist=256`, `candidates=300`, warm index,
100 queries, k=10, native `auto`. This is a shape probe, not the SIFT 10M gate.

## Result

| nprobe | recall@10 | p50 ms | p95 ms | p99 ms | QPS | search RSS MB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 0.353 | 11.77 | 12.70 | 46.72 | 25.10 | 2,976.5 |
| 64 | 0.880 | 66.21 | 69.91 | 100.26 | 10.55 | 2,955.8 |
| 128 | 0.975 | 123.33 | 127.59 | 157.55 | 6.60 | 2,947.3 |
| 256 | 0.993 | 185.17 | 191.02 | 221.79 | 4.67 | 2,961.5 |

Build: 640.2 s for all eight shards; warm: 224.35 s; snapshot 1,247,424,918 B.
The flat float32 rerun from T207 measured 0.9930 recall at p50 192.77 ms, p99
304.52 ms, 3.94 QPS, and 1,842.0 MB RSS on the same corpus.

## Reading

- **Do not quote the nprobe 8 row as a competitive result.** 11.77 ms is fast,
  but recall 0.353 is not a vector index. The synthetic Gaussian corpus has no
  cluster structure for IVF to exploit.
- **Full probe is the honest high-recall point here.** At nprobe 256 the index
  scans every list and matches the flat recall, 0.993, at 185.17 ms and 1.25 GB
  of snapshot bytes. It is slightly faster than the flat float32 scan but uses
  more memory.
- **The middle is a real tradeoff.** nprobe 128 reaches 0.975 at 123.33 ms;
  nprobe 64 reaches 0.880 at 66.21 ms. Neither is a 10M competitive claim on
  this corpus.
- **A clustered or SIFT 10M corpus is needed for the real gate.** T211/T226/
  T229 later ran true SIFT 10M. T164 measured SIFT1M at nprobe 8 with 0.998995
  recall and p50 5.60 ms. The Gaussian result does not contradict that; it
  shows the corpus assumption.

## Harness fix

`experiments.stream_scale.search_shards()` called `store.nearest(vector, k=k)`
without forwarding `--nprobe` or `--candidates`. A resumed run therefore used
the nprobe stored in the index, not the CLI value; a first nprobe 64 attempt
returned exactly the nprobe 8 recall. The harness now passes both values when
the loaded index is `ivf` or `e8ivf`, and
`tests/test_stream_scale.py::test_search_shards_passes_nprobe_and_candidates`
guards the wiring. The table above is from the fixed harness.

## Receipts

- `labs/data/stream_10m_e8ivf.json` (nprobe 8)
- `labs/data/stream_10m_e8ivf_np64.json`
- `labs/data/stream_10m_e8ivf_np128.json`
- `labs/data/stream_10m_e8ivf_np256.json`

## Reproduce

```bash
python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 64 --queries 100 --k 10 \
  --shards 8 --index e8ivf --nlist 256 --nprobe 64 --candidates 300 \
  --compact --batch 10000 --exact-chunk 50000 --isolate-shards --resume \
  --warm-index --max-rss-mb 12000 --root /tmp/mycelium-10m-e8ivf \
  --out labs/data/stream_10m_e8ivf_np64.json
```

The build is reused with `--resume`; each probe count then costs one query
pass, not another 10M build.
