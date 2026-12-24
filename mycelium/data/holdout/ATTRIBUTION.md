# Public holdout data attribution

The JSON fixtures in this directory are frozen, small public datasets from the
UCI Machine Learning Repository. They are **public holdouts**, not hidden test
sets. Each dataset is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The upstream authors and UCI do not endorse this project.

Each fixture keeps the raw numeric feature values and appends zero-valued
columns so the dimension is usable by D4/E8 codec lanes. Class labels are not
included. Splits are deterministic permutations of the source row order; see
`manifest.json` for seeds, counts, and hashes. The upstream archive and source
file SHA-256 hashes are stored in each fixture.

## Iris (`uci-iris-8`)

- Source: <https://archive.ics.uci.edu/static/public/53/iris.zip>
- DOI: [10.24432/C56C76](https://doi.org/10.24432/C56C76)
- Citation: Fisher, R. (1936). Iris [Dataset]. UCI Machine Learning Repository.
  https://doi.org/10.24432/C56C76.
- Attribution: R. A. Fisher; donated by Michael Marshall; UCI Machine Learning
  Repository.
- License: CC BY 4.0.
- Shape: 150 rows, 4 numeric features padded to 8 dimensions. Three frozen
  splits: 100 train / 50 queries each.

## Wine (`uci-wine-16`)

- Source: <https://archive.ics.uci.edu/static/public/109/wine.zip>
- DOI: [10.24432/C5PC7J](https://doi.org/10.24432/C5PC7J)
- Citation: Aeberhard, S. & Forina, M. (1992). Wine [Dataset]. UCI Machine
  Learning Repository. https://doi.org/10.24432/C5PC7J.
- Attribution: Stefan Aeberhard and M. Forina; UCI Machine Learning Repository.
- License: CC BY 4.0.
- Shape: 178 rows, 13 numeric features (cultivar column excluded) padded to 16
  dimensions. Three frozen splits: 128 train / 50 queries each.

## Breast Cancer Wisconsin (Diagnostic) (`uci-cancer-32`)

- Source: <https://archive.ics.uci.edu/static/public/17/breast+cancer+wisconsin+diagnostic.zip>
- DOI: [10.24432/C5DW2B](https://doi.org/10.24432/C5DW2B)
- Citation: Wolberg, W., Mangasarian, O., Street, N., & Street, W. (1993).
  Breast Cancer Wisconsin (Diagnostic) [Dataset]. UCI Machine Learning
  Repository. https://doi.org/10.24432/C5DW2B.
- Attribution: William H. Wolberg, W. Nick Street, and Olvi L. Mangasarian; UCI
  Machine Learning Repository.
- License: CC BY 4.0.
- Shape: 569 rows, 30 numeric features (ID and diagnosis columns excluded)
  padded to 32 dimensions. Three frozen splits: 448 train / 121 queries each.

## Upstream archive hashes

- `iris.zip`: `d11fe30213d36434a0879aab7cb00ce3c812eb7ba2495874438abff7b7b762e9`
- `wine.zip`: `2bae62c4481220623579d4c4fb36b55652b6b75e06e49fa1981b8198362dfdab`
- `breast+cancer+wisconsin+diagnostic.zip`: `bc154869ef13f753f9e2b5a17e248cfe1ba4b6721db7c4da9f4880e40b05d3af`
