# T136 - release the decoded code matrix after the q8 build

## Result

The IVF index keeps a decoded float32 matrix for exact code-space reads and a
q8 matrix for candidate scans. Once the q8 matrix exists, the decoded matrix is
redundant on the normal vector-search path, so the index now drops it and
rebuilds it from the stored codes when a caller asks for code-space data or
when the q8 path is unavailable.

Measured on the 1M x 128 SIFT1M compact `e8ivf` database:

| state | RSS |
| --- | ---: |
| after open | 3,691,568 KiB |
| after `warm_index()` | 3,316,708 KiB |
| after a search | 3,316,996 KiB |

The release saves about 366 MiB of steady-state RSS. Warm time stays at about
0.4 s and the measured search stays in the same range because the q8 scan and
the exact rerank path are unchanged.

`source='codes'` still rebuilds the decoded matrix from `_code_chunks`; the
rebuild takes about 4.8 s on this database and is not on the normal search
path. Adding rows after a release rebuilds the old decoded matrix in original
order before appending, so the cell-order cache stays consistent.

## Evidence

- `labs/data/t136_memory.json`
- `tests/test_ivf.py::test_ivf_q8_release_rebuilds_before_add`
- full suite: `897 passed`
