# Operations audit scripts

These scripts are the repo-owned entry points for long or hardware-sensitive
runs. They keep state out of `/tmp` by default and write both the raw runner
receipt and a `mycelium-audit@1` host envelope.

```bash
python scripts/ops/audit.py doctor
python scripts/ops/audit.py soak --level smoke
python scripts/ops/audit.py --work-dir /srv/mycelium/audit soak --level 24h --resume
python scripts/ops/audit.py scale --profile sift100k --data-dir /data/sift.hdf5
python scripts/ops/audit.py scale --profile sift1m --data-dir /data/sift.hdf5
python scripts/ops/audit.py solve --jobs 20
python scripts/ops/audit.py soak --level smoke --solve-jobs 20
```

The community-facing ladder and receipt rules are in
[docs/AUDIT.md](../../docs/AUDIT.md). The long-run mechanics are in
[docs/SOAK.md](../../docs/SOAK.md).

Convenience wrappers:

```bash
MYCELIUM_SIFT_DATA=/data/sift-128-euclidean.hdf5 scripts/ops/scale-sift-100k.sh
MYCELIUM_SIFT_DATA=/data/sift-128-euclidean.hdf5 scripts/ops/scale-sift-1m.sh
MYCELIUM_AUDIT_DIR=/srv/mycelium/audit scripts/ops/soak-24h.sh
```

The 100k and 1M profiles are opt-in. They do not change `mycelium init` or the
default index threshold.
