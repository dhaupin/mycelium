# T269-API-8ATSD - Community algorithm arena

Schema: `mycelium-algo-arena@1`  
Task key: `T269-API-8ATSD`  
Profile: `full`, seed `7`, k `10`  
Command: `python -m experiments.algo_arena --profile full --trials 3 --task-key T269-API-8ATSD --out labs/data/algo_arena_t269_8atsd.json --report labs/reports/T269_ALGO_ARENA.md`

## Purpose

This arena compares codec lanes on deterministic fixed corpora with exact
top-k truth. It separates measured engine metrics from contributor claims.
Submissions are strict JSON metadata validated against
`schemas/algo_submission.schema.json`; the arena never executes submitted
code and only resolves an in-process registered `codec_id`.

## Corpora

| corpus | dim | train | queries | hash |
| --- | ---: | ---: | ---: | --- |
| digits | 64 | 1197 | 600 | `0226362b8e2d48dc...` |
| 20newsgroups | 64 | 2000 | 500 | `3c111d21b521d466...` |
| repo-text | 64 | 900 | 300 | `7ff203f33d3a7581...` |
| synthetic | 64 | 2000 | 500 | `6a87b32953742f07...` |

## Pareto front

### 20newsgroups

| algorithm | params | bytes | MSE | recall@1 | recall@10 | exact queries |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `d4.packed` | `{"bits": 2}` | 16 | 7.939e-01 | 0.0380 | 0.1114 | 0.0000 |
| `d4.packed` | `{"bits": 3}` | 24 | 2.307e-01 | 0.5000 | 0.6692 | 0.0240 |
| `e8.packed` | `{"bits": 3}` | 25 | 1.884e-01 | 0.5160 | 0.7134 | 0.0220 |
| `d4.packed` | `{"bits": 4}` | 32 | 4.408e-02 | 0.7400 | 0.8294 | 0.0280 |
| `e8.packed` | `{"bits": 4}` | 33 | 3.522e-02 | 0.7640 | 0.8542 | 0.0280 |
| `d4.packed` | `{"bits": 5}` | 40 | 9.654e-03 | 0.8560 | 0.9300 | 0.0620 |
| `e8.packed` | `{"bits": 5}` | 41 | 7.687e-03 | 0.9000 | 0.9350 | 0.0600 |
| `d4.packed` | `{"bits": 6}` | 48 | 2.319e-03 | 0.9380 | 0.9638 | 0.1420 |
| `e8.packed` | `{"bits": 6}` | 49 | 1.818e-03 | 0.9620 | 0.9666 | 0.1860 |
| `d4.packed` | `{"bits": 7}` | 56 | 5.591e-04 | 0.9760 | 0.9820 | 0.3420 |
| `e8.packed` | `{"bits": 7}` | 57 | 4.416e-04 | 0.9720 | 0.9818 | 0.3680 |
| `scalar.int8` | `{}` | 64 | 7.615e-05 | 0.9900 | 0.9936 | 0.6460 |
| `e8.residual` | `{"base_bits": 5, "residual_bits": 5}` | 85 | 2.211e-05 | 0.9900 | 0.9974 | 0.7840 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 4}` | 93 | 5.741e-06 | 0.9980 | 0.9982 | 0.9040 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 5}` | 93 | 5.133e-06 | 1.0000 | 0.9976 | 0.8960 |
| `e8.residual` | `{"base_bits": 5, "residual_bits": 7}` | 101 | 1.253e-06 | 0.9980 | 0.9996 | 0.9580 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 6}` | 101 | 1.200e-06 | 0.9960 | 0.9994 | 0.9540 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 7}` | 109 | 2.922e-07 | 0.9980 | 0.9998 | 0.9760 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 8}` | 117 | 7.188e-08 | 1.0000 | 1.0000 | 0.9940 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 8}` | 117 | 7.188e-08 | 1.0000 | 1.0000 | 0.9940 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 7}` | 117 | 7.033e-08 | 0.9980 | 0.9998 | 0.9920 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 8}` | 118 | 6.494e-08 | 1.0000 | 0.9998 | 0.9920 |
| `e8.residual` | `{"base_bits": 8, "residual_bits": 8}` | 133 | 4.371e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 10}` | 134 | 3.994e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 12}` | 149 | 2.769e-10 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 12}` | 150 | 2.486e-10 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 14}` | 165 | 1.727e-11 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 14}` | 166 | 1.556e-11 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 16}` | 181 | 1.075e-12 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 16}` | 182 | 9.653e-13 | 1.0000 | 1.0000 | 1.0000 |

### digits

| algorithm | params | bytes | MSE | recall@1 | recall@10 | exact queries |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `d4.packed` | `{"bits": 2}` | 16 | 5.559e+01 | 0.0117 | 0.0312 | 0.0000 |
| `d4.packed` | `{"bits": 3}` | 24 | 3.946e+01 | 0.1117 | 0.2225 | 0.0000 |
| `d4.packed` | `{"bits": 4}` | 32 | 2.669e+01 | 0.2750 | 0.4828 | 0.0000 |
| `d4.packed` | `{"bits": 5}` | 40 | 9.473e+00 | 0.6400 | 0.7462 | 0.0017 |
| `e8.packed` | `{"bits": 5}` | 41 | 1.106e+01 | 0.6233 | 0.7587 | 0.0017 |
| `d4.packed` | `{"bits": 6}` | 48 | 2.468e+00 | 0.7483 | 0.8673 | 0.0067 |
| `e8.packed` | `{"bits": 6}` | 49 | 2.734e+00 | 0.7650 | 0.8765 | 0.0017 |
| `d4.packed` | `{"bits": 7}` | 56 | 6.378e-01 | 0.8950 | 0.9285 | 0.0267 |
| `e8.packed` | `{"bits": 7}` | 57 | 6.809e-01 | 0.8583 | 0.9330 | 0.0250 |
| `scalar.int8` | `{}` | 64 | 2.217e-02 | 0.9967 | 0.9965 | 0.7417 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 5}` | 93 | 1.118e-02 | 0.9950 | 0.9912 | 0.5467 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 5}` | 101 | 2.582e-03 | 0.9917 | 0.9963 | 0.7300 |
| `e8.residual` | `{"base_bits": 5, "residual_bits": 7}` | 101 | 2.222e-03 | 0.9950 | 0.9953 | 0.7233 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 7}` | 109 | 5.976e-04 | 0.9950 | 0.9987 | 0.8817 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 7}` | 117 | 1.408e-04 | 1.0000 | 0.9988 | 0.9233 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 8}` | 118 | 1.350e-04 | 0.9967 | 0.9985 | 0.9117 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 10}` | 133 | 9.041e-06 | 1.0000 | 1.0000 | 0.9900 |
| `e8.residual` | `{"base_bits": 8, "residual_bits": 8}` | 133 | 8.824e-06 | 1.0000 | 0.9995 | 0.9867 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 10}` | 134 | 8.625e-06 | 1.0000 | 0.9998 | 0.9867 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 12}` | 149 | 5.816e-07 | 1.0000 | 1.0000 | 0.9950 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 12}` | 150 | 5.394e-07 | 1.0000 | 1.0000 | 0.9983 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 14}` | 165 | 3.549e-08 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 14}` | 166 | 3.344e-08 | 1.0000 | 1.0000 | 0.9983 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 16}` | 181 | 2.193e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 16}` | 182 | 2.071e-09 | 1.0000 | 1.0000 | 1.0000 |

### repo-text

| algorithm | params | bytes | MSE | recall@1 | recall@10 | exact queries |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `d4.packed` | `{"bits": 2}` | 16 | 8.444e-01 | 0.0467 | 0.1730 | 0.0000 |
| `e8.packed` | `{"bits": 2}` | 17 | 7.999e-01 | 0.0900 | 0.2173 | 0.0000 |
| `d4.packed` | `{"bits": 3}` | 24 | 1.847e-01 | 0.6467 | 0.7990 | 0.0000 |
| `e8.packed` | `{"bits": 3}` | 25 | 1.372e-01 | 0.7000 | 0.8250 | 0.0000 |
| `d4.packed` | `{"bits": 4}` | 32 | 3.453e-02 | 0.8000 | 0.9113 | 0.0067 |
| `e8.packed` | `{"bits": 4}` | 33 | 2.526e-02 | 0.8633 | 0.9300 | 0.0233 |
| `d4.packed` | `{"bits": 5}` | 40 | 7.554e-03 | 0.9167 | 0.9550 | 0.0767 |
| `e8.packed` | `{"bits": 5}` | 41 | 5.492e-03 | 0.9433 | 0.9620 | 0.0967 |
| `d4.packed` | `{"bits": 6}` | 48 | 1.764e-03 | 0.9667 | 0.9763 | 0.2767 |
| `e8.packed` | `{"bits": 6}` | 49 | 1.289e-03 | 0.9733 | 0.9787 | 0.2800 |
| `d4.packed` | `{"bits": 7}` | 56 | 4.263e-04 | 0.9867 | 0.9897 | 0.5067 |
| `e8.packed` | `{"bits": 7}` | 57 | 3.118e-04 | 0.9833 | 0.9883 | 0.5167 |
| `scalar.int8` | `{}` | 64 | 5.957e-05 | 0.9933 | 0.9950 | 0.7267 |
| `e8.residual` | `{"base_bits": 5, "residual_bits": 5}` | 85 | 1.187e-05 | 0.9967 | 0.9980 | 0.8733 |
| `e8.residual` | `{"base_bits": 8, "residual_bits": 3}` | 93 | 4.133e-06 | 0.9967 | 1.0000 | 0.9233 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 5}` | 93 | 2.814e-06 | 1.0000 | 0.9993 | 0.9333 |
| `e8.residual` | `{"base_bits": 5, "residual_bits": 7}` | 101 | 6.734e-07 | 1.0000 | 1.0000 | 0.9800 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 5}` | 101 | 6.723e-07 | 1.0000 | 0.9997 | 0.9733 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 6}` | 101 | 6.605e-07 | 1.0000 | 0.9993 | 0.9767 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 7}` | 109 | 1.601e-07 | 1.0000 | 1.0000 | 0.9867 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 7}` | 117 | 3.812e-08 | 1.0000 | 0.9997 | 0.9967 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 8}` | 118 | 3.547e-08 | 1.0000 | 1.0000 | 1.0000 |
| `e8.residual` | `{"base_bits": 8, "residual_bits": 8}` | 133 | 2.307e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 10}` | 134 | 2.172e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 12}` | 149 | 1.511e-10 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 12}` | 150 | 1.367e-10 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 14}` | 165 | 9.394e-12 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 14}` | 166 | 8.511e-12 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 16}` | 181 | 5.870e-13 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 16}` | 182 | 5.308e-13 | 1.0000 | 1.0000 | 1.0000 |

### synthetic

| algorithm | params | bytes | MSE | recall@1 | recall@10 | exact queries |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `d4.packed` | `{"bits": 2}` | 16 | 8.376e+00 | 0.0040 | 0.0118 | 0.0000 |
| `e8.packed` | `{"bits": 2}` | 17 | 7.999e+00 | 0.0100 | 0.0158 | 0.0000 |
| `d4.packed` | `{"bits": 3}` | 24 | 1.702e+00 | 0.2900 | 0.4732 | 0.0000 |
| `e8.packed` | `{"bits": 3}` | 25 | 1.224e+00 | 0.3880 | 0.5298 | 0.0000 |
| `d4.packed` | `{"bits": 4}` | 32 | 3.127e-01 | 0.6380 | 0.7426 | 0.0000 |
| `e8.packed` | `{"bits": 4}` | 33 | 2.239e-01 | 0.6720 | 0.7806 | 0.0000 |
| `d4.packed` | `{"bits": 5}` | 40 | 6.803e-02 | 0.8000 | 0.8674 | 0.0020 |
| `e8.packed` | `{"bits": 5}` | 41 | 4.901e-02 | 0.8440 | 0.8868 | 0.0000 |
| `d4.packed` | `{"bits": 6}` | 48 | 1.595e-02 | 0.9200 | 0.9328 | 0.0160 |
| `e8.packed` | `{"bits": 6}` | 49 | 1.144e-02 | 0.9200 | 0.9386 | 0.0340 |
| `d4.packed` | `{"bits": 7}` | 56 | 3.866e-03 | 0.9660 | 0.9636 | 0.1140 |
| `e8.packed` | `{"bits": 7}` | 57 | 2.766e-03 | 0.9640 | 0.9688 | 0.1800 |
| `scalar.int8` | `{}` | 64 | 5.950e-04 | 0.9800 | 0.9866 | 0.4060 |
| `e8.residual` | `{"base_bits": 5, "residual_bits": 5}` | 85 | 1.022e-04 | 0.9980 | 0.9958 | 0.7060 |
| `e8.residual` | `{"base_bits": 8, "residual_bits": 3}` | 93 | 3.564e-05 | 0.9960 | 0.9972 | 0.7720 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 4}` | 93 | 2.656e-05 | 0.9980 | 0.9968 | 0.8280 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 5}` | 93 | 2.409e-05 | 0.9960 | 0.9964 | 0.8280 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 5}` | 101 | 5.779e-06 | 0.9960 | 0.9988 | 0.9120 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 6}` | 101 | 5.626e-06 | 0.9960 | 0.9980 | 0.9080 |
| `e8.residual` | `{"base_bits": 6, "residual_bits": 7}` | 109 | 1.358e-06 | 0.9980 | 0.9994 | 0.9500 |
| `e8.residual` | `{"base_bits": 7, "residual_bits": 7}` | 117 | 3.271e-07 | 1.0000 | 1.0000 | 0.9800 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 8}` | 118 | 3.002e-07 | 1.0000 | 1.0000 | 0.9780 |
| `e8.residual` | `{"base_bits": 8, "residual_bits": 8}` | 133 | 1.982e-08 | 1.0000 | 1.0000 | 0.9940 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 10}` | 134 | 1.867e-08 | 1.0000 | 1.0000 | 0.9900 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 12}` | 149 | 1.293e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 12}` | 150 | 1.166e-09 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 14}` | 165 | 8.029e-11 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 14}` | 166 | 7.255e-11 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 16}` | 181 | 5.032e-12 | 1.0000 | 1.0000 | 1.0000 |
| `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 16}` | 182 | 4.532e-12 | 1.0000 | 1.0000 | 1.0000 |

## High-recall shelf

The shelf reports the smallest code meeting each recall threshold. A
threshold entry is `null` when no tested lane reaches it on that corpus.

### 20newsgroups

| threshold | algorithm | params | bytes | recall@10 | exact queries |
| --- | --- | --- | ---: | ---: | ---: |
| 0.95 | `d4.packed` | `{"bits": 6}` | 48 | 0.9638 | 0.1420 |
| 0.99 | `scalar.int8` | `{}` | 64 | 0.9936 | 0.6460 |
| 0.995 | `e8.residual` | `{"base_bits": 5, "residual_bits": 5}` | 85 | 0.9974 | 0.7840 |
| 0.999 | `e8.residual` | `{"base_bits": 5, "residual_bits": 7}` | 101 | 0.9996 | 0.9580 |
| 1.0 | `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 8}` | 117 | 1.0000 | 0.9940 |
| exact_query_rate=1 | `e8.residual` | `{"base_bits": 8, "residual_bits": 8}` | 133 | 1.0000 | 1.0000 |

### digits

| threshold | algorithm | params | bytes | recall@10 | exact queries |
| --- | --- | --- | ---: | ---: | ---: |
| 0.95 | `scalar.int8` | `{}` | 64 | 0.9965 | 0.7417 |
| 0.99 | `scalar.int8` | `{}` | 64 | 0.9965 | 0.7417 |
| 0.995 | `scalar.int8` | `{}` | 64 | 0.9965 | 0.7417 |
| 0.999 | `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 10}` | 133 | 1.0000 | 0.9900 |
| 1.0 | `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 10}` | 133 | 1.0000 | 0.9900 |
| exact_query_rate=1 | `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 14}` | 165 | 1.0000 | 1.0000 |

### repo-text

| threshold | algorithm | params | bytes | recall@10 | exact queries |
| --- | --- | --- | ---: | ---: | ---: |
| 0.95 | `d4.packed` | `{"bits": 5}` | 40 | 0.9550 | 0.0767 |
| 0.99 | `scalar.int8` | `{}` | 64 | 0.9950 | 0.7267 |
| 0.995 | `scalar.int8` | `{}` | 64 | 0.9950 | 0.7267 |
| 0.999 | `e8.residual` | `{"base_bits": 7, "residual_bits": 4}` | 93 | 0.9993 | 0.9533 |
| 1.0 | `e8.residual` | `{"base_bits": 8, "residual_bits": 3}` | 93 | 1.0000 | 0.9233 |
| exact_query_rate=1 | `e8.packed-residual-e8-e8` | `{"base_bits": 6, "residual_bits": 8}` | 118 | 1.0000 | 1.0000 |

### synthetic

| threshold | algorithm | params | bytes | recall@10 | exact queries |
| --- | --- | --- | ---: | ---: | ---: |
| 0.95 | `d4.packed` | `{"bits": 7}` | 56 | 0.9636 | 0.1140 |
| 0.99 | `e8.residual` | `{"base_bits": 5, "residual_bits": 5}` | 85 | 0.9958 | 0.7060 |
| 0.995 | `e8.residual` | `{"base_bits": 5, "residual_bits": 5}` | 85 | 0.9958 | 0.7060 |
| 0.999 | `e8.residual` | `{"base_bits": 8, "residual_bits": 5}` | 109 | 0.9994 | 0.9640 |
| 1.0 | `e8.residual` | `{"base_bits": 7, "residual_bits": 7}` | 117 | 1.0000 | 0.9800 |
| exact_query_rate=1 | `e8.packed-residual-e8-hp` | `{"base_bits": 6, "residual_bits": 12}` | 149 | 1.0000 | 1.0000 |

## Caveats

- Recall metrics use exact squared-L2 truth on each fixed train/query split.
- Synthetic corpora are controls, not claims about real embedding workloads.
- Reported timings are single-host wall times and are not scale claims.
- self_reported submission values are never trusted for ranking or promotion.
- No submitted data is executed; a winner needs reviewed in-process code before it can become a lane.
