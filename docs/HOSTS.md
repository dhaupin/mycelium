---
permalink: hosts
layout: default
title: "Hosts and fallback"
description: "Mycelium has one canonical name and one direct Cloudflare Pages origin."
---

# Hosts and fallback

Mycelium has one canonical name and one direct Cloudflare Pages origin. Both
serve the same built `web/dist/` bytes. The canonical name is for stable links and
crawlers; the direct origin is a fallback and a deliberate option for
security-centric users who prefer not to put a custom domain in the request path.

| Role | URL |
| --- | --- |
| Canonical | `https://mycelium.creadev.org` |
| Direct Cloudflare Pages origin | `https://mycelium-pub.pages.dev` |

## No forced host redirect

There is no host-based redirect from the direct origin to the canonical name.
`rel="canonical"`, Open Graph `og:url`, `robots.txt`, and `sitemap.xml` all name
the canonical URL, but those are metadata, not navigation. A user who opens
`mycelium-pub.pages.dev` stays there.

The machine-readable policy is `/host-policy.json`:

```json
{
  "schema": "mycelium-host-policy@1",
  "canonical": "https://mycelium.creadev.org",
  "direct_origin": "https://mycelium-pub.pages.dev",
  "origins": [
    "https://mycelium.creadev.org",
    "https://mycelium-pub.pages.dev"
  ],
  "host_redirect": false,
  "canonical_metadata_only": true,
  "note": "The canonical URL is for crawlers and stable links. The direct Pages origin serves the same bytes with no host redirect, so it remains a fallback. Shard manifests use relative filenames; do not rewrite them to an absolute canonical host.",
  "data_cors": { "path": "/data/*", "allow_origin": "*" },
  "shards": {
    "url_style": "relative",
    "allowed_origins": [
      "https://mycelium.creadev.org",
      "https://mycelium-pub.pages.dev"
    ],
    "fallback": "https://mycelium-pub.pages.dev"
  }
}
```

## Shards and fallback

Portable shard manifests store relative filenames (`shard-000.mycs`, ...). Keep
them relative. Do not rewrite a manifest to an absolute canonical host: a
manifest fetched from either origin must keep working if the other origin is
used as a fallback.

- `web/public/_headers` (copied to `web/dist/_headers`) allows `GET`/`HEAD`/`OPTIONS` from any origin on `/data/*`.
  The data is public; no credentials or cookies are used.
- The CSP `connect-src` allows any HTTPS origin (the two named hosts are the
  defaults), so a shard fallback is not blocked when the domain is down. A page served from either
  host can fetch data or the validation API from the other.
- The edge API is public and stateless and returns
  `Access-Control-Allow-Origin: *`; it accepts no credentials.
- If the canonical name is unavailable, use the direct origin. The content and
  shard files are the same commit.

## What this does not change

- The canonical name remains the only URL in the sitemap and social metadata.
- The direct origin is not a second deployment or a second history.
- No secret, token, KV namespace ID, or account ID is published here.
- Browser compute remains opt-in and local-first; the host choice does not add
  hidden network calls.
