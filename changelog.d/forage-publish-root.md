### Fixed

- `mycelium forage publish <foray-root>` now reads the receipts from `<foray-root>/receipts/` instead of treating the foray manifest at `<foray-root>/foray.json` as a receipt. Passing the receipts directory directly still works.
