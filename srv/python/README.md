# Python sidecar

The production Python sidecar lives at
`integrations/vant/srv/mycelium-sidecar/`. It is the reference `/srv`
implementation for the Vant connector and now also serves the EFI `/call`
route.

```bash
python3 integrations/vant/srv/mycelium-sidecar/main.py --path data/index.npz
```

See `srv/CONTRACT.md` for the shared process contract.
