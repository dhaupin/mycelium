# Sidecars

The Vant integration runs Mycelium as a loopback HTTP sidecar, mirroring the
Synmergia `srv/<name>` bridge pattern. It is not a separate Compose service; it
is a process Vant starts (or a developer runs beside Vant).

| Service | Port | Default | Purpose | Docs |
| --- | --- | --- | --- | --- |
| mycelium-sidecar | 8765 | compact `MyceliumKV` | Vector index/search for Vant `VectorStorage` | [mycelium-sidecar/README.md](./mycelium-sidecar/README.md) |

The sidecar is stdlib-only apart from the Mycelium packages and NumPy. It binds
`127.0.0.1` by default and uses a shared token by default, with optional
read/write/admin token roles.

```bash
python3 mycelium-sidecar/main.py --path mycelium-sidecar/data/index.npz --dim 384
python3 mycelium-sidecar/test_mycelium_sidecar.py
```
