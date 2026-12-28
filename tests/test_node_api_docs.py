"""T470: documented Node/JS API, exports, methods, and options match the package."""

from __future__ import annotations

import json
import re
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
DOC_PATHS = sorted((ROOT / "docs").glob("*.md")) + [
    ROOT / "README.md",
    ROOT / "integrations" / "vant" / "README.md",
    *sorted((ROOT / "web" / "src" / "shared").glob("*.md")),
]
DOC_TEXTS = {path: path.read_text(encoding="utf-8") for path in DOC_PATHS}
README = DOC_TEXTS[ROOT / "integrations" / "vant" / "README.md"]
API_DOC = DOC_TEXTS[ROOT / "docs" / "API.md"]
REMOTE_DOC = DOC_TEXTS[ROOT / "docs" / "REMOTE.md"]
INSTALL_DOC = DOC_TEXTS[ROOT / "docs" / "INSTALL.md"]

PROBE_SCRIPT = r"""
const fs = require('fs');
const os = require('os');
const path = require('path');

function methods(cls) {
    return {
        static: Object.getOwnPropertyNames(cls)
            .filter((name) => !['length', 'name', 'prototype'].includes(name))
            .sort(),
        instance: Object.getOwnPropertyNames(cls.prototype)
            .filter((name) => name !== 'constructor')
            .sort(),
    };
}

async function deltaOptions(MyceliumSnapshot) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mycelium-node-api-'));
    try {
        const vector = [1, 0, 0, 0, 0, 0, 0, 0];
        const item = [{ id: 'b', vector, payload: { n: 2 } }];
        const make = (name) => {
            const snap = MyceliumSnapshot.create(8, [
                { id: 'a', vector, payload: { n: 1 } },
            ]);
            const file = path.join(dir, name);
            snap.save(file);
            return { snap, file };
        };
        const first = make('records-off.mycs');
        const recordsOff = first.snap.append(first.file, item, {
            compact_records: 1,
            auto_compact: false,
        });
        const second = make('records-on.mycs');
        const recordsOn = second.snap.append(second.file, item, {
            compact_records: 1,
        });
        const third = make('bytes-on.mycs');
        const bytesOn = third.snap.append(third.file, item, {
            compact_bytes: 1,
        });
        const fourth = make('bytes-off.mycs');
        const bytesOff = fourth.snap.append(fourth.file, item, {
            compact_bytes: 1,
            auto_compact: false,
        });
        return {
            auto_compact_off: !recordsOff.compacted && recordsOff.mode === 'delta',
            auto_compact_on: Boolean(recordsOn.compacted),
            compact_records: Boolean(recordsOn.compacted),
            compact_bytes: Boolean(bytesOn.compacted),
            bytes_auto_off: !bytesOff.compacted && bytesOff.mode === 'delta',
        };
    } finally {
        fs.rmSync(dir, { recursive: true, force: true });
    }
}

(async () => {
    const specs = [
        'mycelium-db',
        'mycelium-db/package.json',
        'mycelium-db/vant',
        'mycelium-db/vant/connector',
        'mycelium-db/vant/snapshot',
        'mycelium-db/vant/adapter',
        'mycelium-db/vant/mycelium-range',
        'mycelium-db/vant/sharded-snapshot',
        'mycelium-db/vant/payload-filter',
        'mycelium-db/vant/payload-index',
    ];
    const modules = {};
    for (const spec of specs) {
        const loaded = require(spec);
        modules[spec] = spec.endsWith('/package.json')
            ? { keys: Object.keys(loaded).sort() }
            : { keys: Object.keys(loaded).sort() };
    }

    const { MyceliumSnapshot } = require('mycelium-db');
    const { MyceliumConnector } = require('mycelium-db/vant');
    const { MyceliumSnapshotConnector, MyceliumSnapshotError } = require(
        'mycelium-db/vant/snapshot'
    );
    const { MyceliumAdapter, chunkText, collectDocuments } = require(
        'mycelium-db/vant/adapter'
    );
    const {
        HttpRangeSource,
        RemoteMycs4,
        VectorShardedRemote,
        routeVectorShards,
    } = require('mycelium-db/vant/mycelium-range');
    const { ShardedSnapshot } = require('mycelium-db/vant/sharded-snapshot');

    const connector = new MyceliumConnector({
        url: 'http://example.test/',
        token: 'tok',
        collection: 'col',
        embed: (text) => [text.length, 0, 0, 0],
        dim: 4,
        timeoutMs: 1234,
    });
    const snapshotConnector = new MyceliumSnapshotConnector({
        path: '/tmp/example.mycs',
        embed: (text) => [text.length, 0, 0, 0, 0, 0, 0, 0],
        dim: 8,
        write: true,
        compact: 'auto',
    });
    class FakeVectorStorage {
        constructor({ connector: inner }) {
            this.connector = inner;
        }
    }
    const adapter = new MyceliumAdapter({
        VectorStorage: FakeVectorStorage,
        embed: (text) => [text.length, 0, 0, 0],
        url: 'http://example.test/',
    });
    const source = new HttpRangeSource('http://example.test/corpus.mycs4', {
        headers: { 'X-Test': '1' },
        token: 'tok',
        fetchImpl: async () => {
            throw new Error('unused');
        },
    });

    const payload = {
        modules,
        classes: {
            MyceliumSnapshot: methods(MyceliumSnapshot),
            MyceliumConnector: methods(MyceliumConnector),
            MyceliumSnapshotConnector: methods(MyceliumSnapshotConnector),
            MyceliumSnapshotError: methods(MyceliumSnapshotError),
            MyceliumAdapter: methods(MyceliumAdapter),
            HttpRangeSource: methods(HttpRangeSource),
            RemoteMycs4: methods(RemoteMycs4),
            VectorShardedRemote: methods(VectorShardedRemote),
            ShardedSnapshot: methods(ShardedSnapshot),
        },
        helpers: {
            chunkText: typeof chunkText,
            collectDocuments: typeof collectDocuments,
            routeVectorShards: typeof routeVectorShards,
        },
        runtime: {
            connector: {
                url: connector.url,
                token: connector.token,
                collection: connector.collection,
                dim: connector.dim,
                timeoutMs: connector.timeoutMs,
                embed: typeof connector.embed,
            },
            snapshotConnector: {
                path: snapshotConnector.path,
                embed: typeof snapshotConnector.embed,
                dim: snapshotConnector.dim,
                write: snapshotConnector.write,
                compactMode: snapshotConnector.compactMode,
            },
            adapter: {
                VectorStorage: typeof FakeVectorStorage,
                url: adapter.connector.url,
                embed: typeof adapter.connector.embed,
                connector: adapter.connector instanceof MyceliumConnector,
            },
            httpRangeSource: {
                headers: source.headers,
                fetchImpl: typeof source.fetchImpl,
            },
        },
        deltaOptions: await deltaOptions(MyceliumSnapshot),
    };
    process.stdout.write(JSON.stringify(payload));
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
"""


@lru_cache(maxsize=1)
def _probe() -> dict:
    completed = subprocess.run(
        ["node", "-e", PROBE_SCRIPT],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def _method_names(cls: str, kind: str) -> set[str]:
    return set(_probe()["classes"][cls][kind])


def _module_keys(spec: str) -> set[str]:
    return set(_probe()["modules"][spec]["keys"])


def _balanced_object(text: str, open_index: int) -> str:
    assert text[open_index] == "{"
    depth = 0
    quote = None
    escaped = False
    for index in range(open_index, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[open_index + 1 : index]
    raise AssertionError("unbalanced object literal in docs")


def _object_keys(inner: str) -> set[str]:
    pieces = []
    depth = 0
    quote = None
    escaped = False
    start = 0
    for index, char in enumerate(inner):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"`":
            quote = char
        elif char in "{[(":
            depth += 1
        elif char in "}])":
            depth -= 1
        elif char == "," and depth == 0:
            pieces.append(inner[start:index])
            start = index + 1
    pieces.append(inner[start:])
    keys = set()
    for piece in pieces:
        match = re.match(r"\s*([A-Za-z_]\w*)", piece)
        if match:
            keys.add(match.group(1))
    return keys


def _constructor_options(cls: str) -> set[str]:
    options = set()
    pattern = re.compile(rf"new\s+{cls}\s*\(\s*\{{")
    for path, text in DOC_TEXTS.items():
        if path.name in {"how.md", "what.md", "why.md"} and path.parent.name == "docs":
            continue
        for match in pattern.finditer(text):
            brace = text.index("{", match.start())
            options |= _object_keys(_balanced_object(text, brace))
    return options


def _call_options(text: str, call: str) -> set[str]:
    options = set()
    for match in re.finditer(rf"\b{re.escape(call)}\s*\(", text):
        cursor = match.end()
        depth = 1
        quote = None
        escaped = False
        comma_seen = False
        while cursor < len(text) and depth:
            char = text[cursor]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
            elif char in "'\"`":
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 1:
                comma_seen = True
            elif char == "{" and depth == 1 and comma_seen:
                options |= _object_keys(_balanced_object(text, cursor))
                break
            cursor += 1
    return options


def test_package_exports_and_node_modules_load():
    probe = _probe()
    expected = {
        "mycelium-db": {"MyceliumSnapshot", "parseMycs4", "readMycs4Record"},
        "mycelium-db/vant": {"MyceliumConnector", "MyceliumError", "mycelium"},
        "mycelium-db/vant/connector": {
            "MyceliumConnector",
            "MyceliumError",
            "mycelium",
        },
        "mycelium-db/vant/snapshot": {
            "MyceliumSnapshotConnector",
            "MyceliumSnapshotError",
            "myceliumSnapshot",
        },
        "mycelium-db/vant/adapter": {
            "MyceliumAdapter",
            "chunkText",
            "collectDocuments",
        },
        "mycelium-db/vant/mycelium-range": {
            "HttpRangeSource",
            "RemoteMycs4",
            "VectorShardedRemote",
            "routeVectorShards",
        },
        "mycelium-db/vant/sharded-snapshot": {"ShardedSnapshot"},
        "mycelium-db/vant/payload-filter": {"compileWhere", "deepEqual"},
        "mycelium-db/vant/payload-index": {"PayloadIndex", "candidateKeys"},
    }
    assert set(probe["modules"]) == set(expected) | {"mycelium-db/package.json"}
    for spec, names in expected.items():
        assert names <= _module_keys(spec), f"{spec} missing exports {names - _module_keys(spec)}"
    assert PACKAGE["main"] == PACKAGE["exports"]["."].lstrip("./")
    for spec, target in PACKAGE["exports"].items():
        if "*" in spec:
            continue
        assert (ROOT / target).is_file(), f"exports {spec} -> {target} does not exist"
    for required in (
        "integrations/vant/README.md",
        "integrations/vant/lib/",
        "integrations/vant/bin/mycelium-db.js",
        "shared/",
    ):
        assert required in PACKAGE["files"]
    assert probe["helpers"] == {
        "chunkText": "function",
        "collectDocuments": "function",
        "routeVectorShards": "function",
    }


def test_documented_node_exports_and_static_calls_exist():
    docs_text = "\n".join(DOC_TEXTS.values())
    class_names = (
        "MyceliumSnapshot",
        "MyceliumSnapshotConnector",
        "MyceliumConnector",
        "MyceliumAdapter",
        "RemoteMycs4",
        "VectorShardedRemote",
        "HttpRangeSource",
        "ShardedSnapshot",
    )
    static_calls = set()
    for cls in class_names:
        for name in re.findall(rf"\b{cls}\.([A-Za-z_]\w*)\s*\(", docs_text):
            static_calls.add((cls, name))
    assert static_calls
    for cls, name in sorted(static_calls):
        assert name in _method_names(cls, "static"), (
            f"docs name missing static method {cls}.{name}"
        )

    specs = set(re.findall(r"require\(['\"](mycelium-db(?:/[^'\"]*)?)['\"]\)", docs_text))
    assert "mycelium-db" in specs and "mycelium-db/vant" in specs
    for spec in specs:
        assert spec in _probe()["modules"], f"docs require unknown package spec {spec}"
    for names, spec in re.findall(
        r"const\s*\{([^}]+)\}\s*=\s*require\(['\"](mycelium-db(?:/[^'\"]*)?)['\"]\)",
        docs_text,
    ):
        assert spec in _probe()["modules"]
        imported = {
            part.strip().split(":", 1)[0].strip()
            for part in names.split(",")
            if part.strip()
        }
        assert imported <= _module_keys(spec), (
            f"docs destructure missing exports {imported - _module_keys(spec)} from {spec}"
        )

    for helper in ("parseMycs4", "readMycs4Record"):
        assert re.search(rf"\b{helper}\s*\(", docs_text)
        assert helper in _module_keys("mycelium-db")
    assert "routeVectorShards" in _module_keys("mycelium-db/vant/mycelium-range")
    assert re.search(r"\brouteVectorShards\s*\(", docs_text)


def test_documented_node_methods_exist():
    node_doc = " ".join(API_DOC.split("## Node", 1)[1].split())
    assert "`searchBatch()`" in node_doc
    assert "searchBatch" in _method_names("MyceliumSnapshot", "instance")

    http_part = node_doc.split(
        "The HTTP Vant connector exposes ", 1
    )[1].split("; the local snapshot connector exposes", 1)[0]
    http_methods = {name for name in re.findall(r"`([A-Za-z_]\w*)`", http_part)}
    assert {"searchAsync", "searchBatchAsync", "getAsync", "getManyAsync",
            "scanAsync", "countAsync"} <= http_methods
    for name in http_methods:
        assert name in _method_names("MyceliumConnector", "instance"), name

    local_part = node_doc.split(
        "; the local snapshot connector exposes ", 1
    )[1].split("; writes need", 1)[0]
    local_methods = {name for name in re.findall(r"`([A-Za-z_]\w*)`", local_part)}
    assert {"searchAsync", "searchBatchAsync", "addAsync", "addBulk",
            "deleteAsync", "deleteBulk", "compact", "close"} <= local_methods
    for name in local_methods:
        assert name in _method_names("MyceliumSnapshotConnector", "instance"), name

    for receiver, cls in {
        "snapshot": "MyceliumSnapshot",
        "snap": "MyceliumSnapshot",
        "adapter": "MyceliumAdapter",
    }.items():
        text = "\n".join(
            DOC_TEXTS[path]
            for path in (
                ROOT / "integrations" / "vant" / "README.md",
                ROOT / "docs" / "INSTALL.md",
            )
        )
        for name in re.findall(rf"\b{receiver}\.([A-Za-z_]\w*)\s*\(", text):
            assert name in _method_names(cls, "instance"), (
                f"docs name missing {cls}.{name}()"
            )
    # README uses `connector` for the HTTP connector and the snapshot connector.
    connector_methods = (
        _method_names("MyceliumConnector", "instance")
        | _method_names("MyceliumSnapshotConnector", "instance")
    )
    for name in re.findall(r"\bconnector\.([A-Za-z_]\w*)\s*\(", README):
        assert name in connector_methods, f"README names missing connector.{name}()"

    for name in re.findall(r"\bsnapshot\.([A-Za-z_]\w*)\s*\(", REMOTE_DOC):
        assert name in _method_names("RemoteMycs4", "instance"), (
            f"docs/REMOTE names missing RemoteMycs4.{name}()"
        )
    for name in re.findall(r"\bVectorShardedRemote\.([A-Za-z_]\w*)\s*\(", REMOTE_DOC):
        assert name in _method_names("VectorShardedRemote", "static")
    for name in re.findall(r"\bShardedSnapshot\.([A-Za-z_]\w*)\s*\(", README):
        assert name in _method_names("ShardedSnapshot", "static")


def _assert_source_option(source: Path, option: str) -> None:
    text = source.read_text(encoding="utf-8")
    assert re.search(rf"(?:config|options)\.{re.escape(option)}\b", text), (
        f"{source.name} does not read documented option {option!r}"
    )


def test_documented_node_options_exist_and_are_honoured():
    probe = _probe()
    runtime = probe["runtime"]

    connector_options = _constructor_options("MyceliumConnector")
    assert {"collection", "url", "embed"} <= connector_options
    for option in sorted(connector_options):
        _assert_source_option(
            ROOT / "integrations" / "vant" / "lib" / "connectors" / "mycelium.js",
            option,
        )
    assert runtime["connector"] == {
        "url": "http://example.test",
        "token": "tok",
        "collection": "col",
        "dim": 4,
        "timeoutMs": 1234,
        "embed": "function",
    }

    snapshot_options = _constructor_options("MyceliumSnapshotConnector")
    assert {"path", "embed", "write", "compact"} <= snapshot_options
    for option in sorted(snapshot_options):
        _assert_source_option(
            ROOT
            / "integrations"
            / "vant"
            / "lib"
            / "connectors"
            / "mycelium-snapshot.js",
            option,
        )
    assert runtime["snapshotConnector"] == {
        "path": "/tmp/example.mycs",
        "embed": "function",
        "dim": 8,
        "write": True,
        "compactMode": "auto",
    }
    assert re.search(r"writes need `write: true`", API_DOC) or "`write: true`" in API_DOC
    _assert_source_option(
        ROOT
        / "integrations"
        / "vant"
        / "lib"
        / "connectors"
        / "mycelium-snapshot.js",
        "write",
    )

    adapter_options = _constructor_options("MyceliumAdapter")
    assert {"VectorStorage", "embed", "url"} <= adapter_options
    for option in sorted(adapter_options):
        _assert_source_option(
            ROOT / "integrations" / "vant" / "lib" / "adapters" / "mycelium.js",
            option,
        )
    assert runtime["adapter"] == {
        "VectorStorage": "function",
        "url": "http://example.test",
        "embed": "function",
        "connector": True,
    }
    assert "maxFiles" in _call_options(README, "adapter.indexBrain")
    _assert_source_option(
        ROOT / "integrations" / "vant" / "lib" / "adapters" / "mycelium.js",
        "maxFiles",
    )

    delta_options = set(
        re.findall(
            r"accept `(compact_records)`, `(compact_bytes)`, and `(auto_compact)`",
            README,
        )[0]
    )
    assert delta_options == {"compact_records", "compact_bytes", "auto_compact"}
    for option in sorted(delta_options):
        _assert_source_option(
            ROOT / "integrations" / "vant" / "lib" / "mycelium-snapshot.js",
            option,
        )
    assert all(probe["deltaOptions"].values()), probe["deltaOptions"]

    remote_options = _call_options(REMOTE_DOC, "RemoteMycs4.open")
    remote_options |= _call_options(REMOTE_DOC, "record")
    remote_options.add("fetchImpl")
    assert {"headers", "token", "fetchImpl", "verify"} <= remote_options
    for option in sorted(remote_options):
        _assert_source_option(
            ROOT / "integrations" / "vant" / "lib" / "mycelium-range.js",
            option,
        )
    assert runtime["httpRangeSource"]["headers"]["X-Test"] == "1"
    assert runtime["httpRangeSource"]["headers"]["Authorization"] == "Bearer tok"
    assert runtime["httpRangeSource"]["fetchImpl"] == "function"
