"""HTTP helpers shared by the remote snapshot and replication readers."""

from __future__ import annotations

import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit


class SameOriginRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only within the original scheme and authority.

    Bearer tokens and signed query strings must not be forwarded to a different
    host after a redirect.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urlsplit(req.full_url)
        target = urljoin(req.full_url, newurl)
        new = urlsplit(target)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            raise urllib.error.URLError(
                f"HTTP redirect left the original origin: {old.netloc} -> {new.netloc}"
            )
        return super().redirect_request(req, fp, code, msg, headers, target)


_OPENER = urllib.request.build_opener(SameOriginRedirectHandler())


def open_url(request, timeout):
    return _OPENER.open(request, timeout=timeout)
