"""Browser colony view and local haul progress wiring.

The value checks live in the Node tests (``tests/colony_client.test.mjs``,
``tests/forage_progress.test.mjs``, ``tests/gistory_codec.test.mjs``). These
tests pin the source wiring: routes, menu, honesty copy, and the rule that
credentials stay in memory and the relay is contacted only on a user action.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "web" / "src" / "pages"
PUBLIC_JS = ROOT / "web" / "public" / "js"
SITE = ROOT / "site.config.js"


def _text(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_colony_route_is_in_the_menu_and_the_prerender_table():
    site = SITE.read_text(encoding="utf-8")
    assert "path: '/colony'" in site
    assert "{ label: 'Colony', to: '/colony', group: 'site' }" in site
    routes = _text("routes.jsx")
    assert "import Colony from './Colony.jsx'" in routes
    assert "{ path: '/colony', element: <Colony /> }" in routes
    nav = _text("nav.js")
    assert "{ label: 'Colony view', to: '/colony' }" in nav
    generated = (ROOT / "web" / "src" / "site.config.js").read_text(encoding="utf-8")
    assert '"label": "Colony"' in generated
    assert '"to": "/colony"' in generated
    assert '"path": "/colony"' in generated


def test_pools_page_reads_a_local_haul_and_links_the_colony_view():
    source = _text("Pools.jsx")
    flat = _flat(source)
    for needle in (
        "/js/forage-progress.mjs",
        'id="haul-folder"',
        'id="haul-files"',
        "webkitdirectory",
        "selectReceiptPaths",
        "progressFromEntries",
        "Your haul in this browser",
        "forage pools --dir",
        "Nothing is uploaded and no token is needed",
        "does not recompute",
        'to="/colony"',
        "signed",
        "unsigned",
        "left",
    ):
        assert needle in flat, needle
    # Only the catalog fetch is a direct request; haul files stay in the tab.
    assert source.count("fetch(") == 1
    assert "mycelium-sync" not in source


def test_colony_page_is_a_view_not_an_authority_and_needs_no_token():
    source = _text("Colony.jsx")
    flat = _flat(source)
    for needle in (
        "Colony view",
        "It is a view, not an authority.",
        "no relay request on",
        "A view, not an authority",
        "Local with no token",
        "The passphrase stays in this tab",
        "It is never sent to the relay",
        "/js/colony-client.mjs",
        "createColonyClient",
        "readColony",
        "joinColony",
        "Forget credentials",
        "colony-roster",
        "current shard",
        "forage devices",
        "mycelium-sync.creadev.org",
        "GS1-",
    ):
        assert needle in flat, needle
    assert "fetch(" not in source, "the page contacts the relay only through the client action"
    assert "localStorage" not in source
    assert "sessionStorage" not in source
    # The roster table renders only after a read or join result exists.
    assert "{view && (" in source


def test_browser_sync_modules_keep_credentials_in_memory():
    modules = [
        PUBLIC_JS / "gistory-codec.mjs",
        PUBLIC_JS / "forage-progress.mjs",
        PUBLIC_JS / "colony-client.mjs",
        PAGES / "Colony.jsx",
        PAGES / "Pools.jsx",
    ]
    for path in modules:
        source = path.read_text(encoding="utf-8")
        for forbidden in ("localStorage", "sessionStorage", "indexedDB", "document.cookie", "sendBeacon"):
            assert forbidden not in source, f"{path.name}: {forbidden}"
    for path in modules[:3]:
        source = path.read_text(encoding="utf-8")
        assert "node:" not in source, f"{path.name} must stay browser-safe"
    codec = (PUBLIC_JS / "gistory-codec.mjs").read_text(encoding="utf-8")
    for needle in ("PBKDF2", "AES-GCM", "deflate-raw", "parsePairingToken", "deviceIdFor", "'read-'"):
        assert needle in codec, needle
    client = (PUBLIC_JS / "colony-client.mjs").read_text(encoding="utf-8")
    for needle in (
        "/sync/handshake",
        "/sync/status",
        "/sync/pull",
        "/sync/push",
        "x-gistry-write-secret",
        "fetchImpl",
        "mycelium-devices@1",
        "a view of decrypted chain snapshots",
    ):
        assert needle in client, needle
    assert not any(token in client for token in ("node:", "document.", "window.")), "client stays portable"
    progress = (PUBLIC_JS / "forage-progress.mjs").read_text(encoding="utf-8")
    assert "fetch(" not in progress and "fetchImpl" not in progress, "the progress module never contacts the network"


def test_browser_colony_client_uses_the_vendored_qos_files():
    import json

    client = (PUBLIC_JS / "colony-client.mjs").read_text(encoding="utf-8")
    for needle in (
        "./vendor/creadev-qos/retry.js",
        "./vendor/creadev-qos/timeout.js",
        "CircuitBreaker",
        "withRetry",
        "timeoutSignal",
        "circuit_open",
        "timeoutMs",
        "DEFAULT_TIMEOUT_MS = 15000",
        "retryStatuses",
    ):
        assert needle in client, needle
    vendor = PUBLIC_JS / "vendor" / "creadev-qos"
    for name in ("retry.js", "clock.js", "clock-guard.js", "timeout.js", "LICENSE", "README.md"):
        assert (vendor / name).is_file(), name
    assert (vendor / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
    readme = (vendor / "README.md").read_text(encoding="utf-8")
    assert "@creadev.org/qos" in readme and "0.7.2" in readme
    script = (ROOT / "scripts" / "vendor_qos.mjs").read_text(encoding="utf-8")
    for needle in ("dist/retry.js", "dist/clock.js", "dist/clock-guard.js", "dist/timeout.js", "--check"):
        assert needle in script, needle
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    assert pkg["devDependencies"]["@creadev.org/qos"] == "0.7.2"
    assert pkg["scripts"]["vendor:qos"] == "node scripts/vendor_qos.mjs"
    assert pkg["scripts"]["vendor:qos:check"] == "node scripts/vendor_qos.mjs --check"
    docs = (ROOT / "docs" / "FORAGE.md").read_text(encoding="utf-8")
    assert "@creadev.org/qos" in docs and "circuit" in docs.lower()


def test_forage_docs_link_the_browser_views():
    docs = (ROOT / "docs" / "FORAGE.md").read_text(encoding="utf-8")
    assert "## In the browser" in docs
    assert "https://mycelium.creadev.org/pools" in docs
    assert "https://mycelium.creadev.org/colony" in docs
    assert "https://mycelium-sync.creadev.org" in docs
    assert "not an authority" in docs
    assert "never written to disk" in docs
