### Added

- `mycelium forage run foray.json --out receipts/` expands a pinned grid of lane specs, evaluates each unit on the pinned corpus profile, and writes one content-addressed receipt per unit; `mycelium forage verify receipts/` recomputes every receipt and fails on a mismatch. Receipts are data only; signing and colony sync are later phases.
