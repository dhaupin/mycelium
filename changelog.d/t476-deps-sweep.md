### Changed

- Dependency sweep. Root: `packstruct` 1.1.5 -> 1.2.0, `poststruct` 1.6.0 -> 1.7.0, `wrangler` 4.176.0 -> 4.177.0 (workerd 20261217.1). Web: `vite` 8.4.4 -> 8.4.6, `@vitejs/plugin-react` 6.3.1 -> 6.4.0. All pins stay exact.
- The docs lane moves to freestruct v1.7.0, which is the pin the coreforge 1.11.3 template carries: the engine now validates the site identity through `site-identity`, and the docs header carries the suite launcher.
- `tests/test_content_gates.py` holds the new `packstruct` and `poststruct` pins.
- Gates on the bump: `build` 31 pages with HEAD and SHIPPED PASS, `content` 42 gates, `doctor` 52 gates, `eyes:check` 24 slots on unchanged baselines, and the Node suite at 391 passed / 1 skipped.
