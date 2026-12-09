# web

Static site for the mycelium experiments. Everything is plain HTML/JS with no
server code and no runtime dependencies, so it can be served directly.

`lab.html` is the local browser lane lab. It starts only after explicit consent,
uses one Web Worker, and has no upload path.

## Rebuild

```bash
python -m experiments.build_web
```

This regenerates every page in this directory from the geometry code.

## Cloudflare Pages

The site is committed prebuilt, so the simplest setup needs no build step:

- Framework preset: **None**
- Build command: *(leave empty)*
- Build output directory: **web**

If you prefer Cloudflare to rebuild it on each deploy, set:

- Build command: `pip install -e . && python -m experiments.build_web`
- Build output directory: `web`

The prebuilt route is faster and avoids installing numpy/scipy in the build
image.
