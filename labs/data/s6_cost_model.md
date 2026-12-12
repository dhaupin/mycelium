| Source | Corpus | Count | Index | Recall | p50 ms | QPS | B/vector | B/query | RSS/1M MB | Build s/1M | CPU $/1M queries |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| t121_1m.json | sift1m | 1,000,000 | e8ivf | 0.9980 | 87.87 | 9.98 | 241.77 | 72532.30 | 10415.8 | 1136.8 | 2.7833 |
| t123_1m.json | sift1m | 1,000,000 | e8ivf | 0.9985 | 13.48 | 65.74 | 241.77 | 72532.30 | 9622.9 | 62.6 | 0.4225 |
| stream_10m.json | synthetic-gaussian | 10,000,000 | flat | 0.9940 | 1005.30 | 0.93 | 184.92 | 1849226469.00 | 460.9 | 83.3 | 29.8686 |
| stream_scale_smoke.json | sift1m-subset | 20,000 | e8ivf | 0.9970 | 1.75 | 568.37 | 249.97 | 4999484.00 | 6355.0 | 1490.5 | 0.0489 |
| scale-run-100k.json | synthetic-gaussian | 100,000 | flat | 1.0000 | 19.35 | 49.17 | 239.54 | 23953594.00 | 3407.0 | 32.5 | 0.5649 |
