"""T469: documented Python API and config names/defaults match the code."""

from __future__ import annotations

import builtins
import inspect
import re
from pathlib import Path

import pytest

import mycelium
from mycelium import (
    BackupStore,
    BranchStore,
    ChangeFeed,
    Collection,
    Match,
    MyceliumDB,
    MyceliumKV,
    SearchExplain,
    ShardedDB,
    ShardedSearch,
    VectorShardedDB,
    VectorShardedRemote,
    collection_capabilities,
    open_collection,
    select_lane,
)
from mycelium.lane_select import NEAR_EXACT_RECALL, LaneSelector
from mycelium.store.codecs import CODECS
from mycelium.store.e8_index import E8IVFPQIndex
from mycelium.store.ivf import D4IVFPQIndex
from mycelium.store.kv import AUTO_INDEX_THRESHOLD, INDEX_KWARG_NAMES
from mycelium.store.lane_spec import HIGH_RECALL_KERNELS

ROOT = Path(__file__).resolve().parents[1]
API_DOC = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
DB_DOC = (ROOT / "docs" / "DB.md").read_text(encoding="utf-8")
SNAPSHOT_JS = (
    ROOT / "integrations" / "vant" / "lib" / "mycelium-snapshot.js"
).read_text(encoding="utf-8")
HTTP_CONNECTOR_JS = (
    ROOT / "integrations" / "vant" / "lib" / "connectors" / "mycelium.js"
).read_text(encoding="utf-8")
SNAPSHOT_CONNECTOR_JS = (
    ROOT
    / "integrations"
    / "vant"
    / "lib"
    / "connectors"
    / "mycelium-snapshot.js"
).read_text(encoding="utf-8")


def _inline_code(text: str) -> list[str]:
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return re.findall(r"`([^`\n]+)`", text)


def _params(fn) -> dict[str, inspect.Parameter]:
    return inspect.signature(fn).parameters


def _defaults(fn) -> dict[str, object]:
    return {
        name: parameter.default
        for name, parameter in _params(fn).items()
        if parameter.default is not inspect.Parameter.empty
    }


def test_documented_classes_and_functions_exist():
    classes = set()
    for span in _inline_code(API_DOC):
        match = re.match(r"(?:mycelium\.)?([A-Z][a-z][A-Za-z0-9]*)(?:[.\s(]|$)", span)
        if match:
            classes.add(match.group(1))
    assert "MyceliumSnapshot" in classes
    assert "class MyceliumSnapshot" in SNAPSHOT_JS
    for name in classes - {"MyceliumSnapshot"}:
        if hasattr(builtins, name):
            continue
        assert hasattr(mycelium, name), f"docs/API.md names missing Python class {name}"
        assert name in mycelium.__all__, f"{name} is missing from mycelium.__all__"

    for name in ("open_collection", "collection_capabilities", "select_lane"):
        assert f"`{name}(" in API_DOC
        assert callable(getattr(mycelium, name))


def test_documented_handle_methods_and_shapes_exist():
    operations = set()
    for span in _inline_code(API_DOC):
        match = re.match(r"handle\.([a-z_][a-z0-9_]*)\(", span)
        if match:
            operations.add(match.group(1))
    assert operations == {"get", "search", "search_batch", "count", "scan", "stats", "close"}
    for name in operations:
        assert hasattr(MyceliumDB, name), f"docs/API.md names missing handle method {name}"
        assert hasattr(Collection, name), f"Collection protocol lacks {name}"

    assert _defaults(MyceliumDB.search) == {
        "k": 10,
        "where": None,
        "source": None,
    }
    assert _defaults(MyceliumDB.search_batch)["k"] == 10
    assert _defaults(MyceliumDB.count) == {
        "where": None,
        "prefix": None,
        "after": None,
        "before": None,
        "start": None,
        "end": None,
    }
    assert _defaults(MyceliumDB.scan) == {
        "prefix": None,
        "where": None,
        "limit": 100,
        "after": None,
        "before": None,
        "reverse": False,
        "include_vectors": False,
        "start": None,
        "end": None,
    }

    assert not hasattr(ShardedSearch, "count")
    assert not hasattr(ShardedSearch, "scan")
    for name in ("get", "search_batch", "count", "scan"):
        assert not hasattr(VectorShardedRemote, name)
    assert hasattr(ShardedDB, "search") and hasattr(VectorShardedDB, "search")


def test_documented_write_and_operation_methods_exist():
    for name in (
        "put",
        "put_many",
        "write_batch",
        "delete",
        "delete_many",
        "delete_where",
        "update",
        "update_where",
        "update_range",
        "delete_range",
        "transaction",
        "compare_and_set",
        "delete_if",
        "restore",
        "backup",
        "verify",
        "branch",
        "branch_store",
        "export_portable",
        "import_portable",
        "search_with_budget",
        "plan_filter",
    ):
        assert hasattr(MyceliumDB, name), f"docs/API.md names missing method {name}"
        assert f"`{name}`" in API_DOC or f"`{name}(" in API_DOC

    for owner, names in {
        BackupStore: ("verify", "prune"),
        BranchStore: ("create", "merge", "checkout"),
        ChangeFeed: ("verify", "prune", "get_checkpoint", "set_checkpoint"),
    }.items():
        for name in names:
            assert hasattr(owner, name), f"{owner.__name__} lacks {name}"

    for name in ("compare", "replicate", "BackupStore", "BranchStore", "ChangeFeed"):
        assert hasattr(mycelium, name)
    for name in ("verify", "prune", "get_checkpoint", "set_checkpoint"):
        assert f"`{name}`" in API_DOC


def test_documented_node_methods_exist():
    node_doc = API_DOC.split("## Node", 1)[1]
    assert "class MyceliumSnapshot" in SNAPSHOT_JS
    assert "`searchBatch()`" in node_doc
    assert re.search(r"(?:async\s+)?searchBatch\s*\(", SNAPSHOT_JS)
    for name in (
        "searchAsync",
        "searchBatchAsync",
        "getAsync",
        "getManyAsync",
        "scanAsync",
        "countAsync",
    ):
        assert f"`{name}`" in node_doc, name
        assert re.search(
            rf"(?:async\s+)?{name}\s*\(", HTTP_CONNECTOR_JS + SNAPSHOT_CONNECTOR_JS
        ), f"docs/API.md names missing Node method {name}"
    for name in ("addAsync", "addBulk", "deleteAsync", "deleteBulk", "compact", "close"):
        assert f"`{name}`" in node_doc, name
        assert re.search(rf"(?:async\s+)?{name}\s*\(", SNAPSHOT_CONNECTOR_JS), name


def test_documented_index_values_and_auto_defaults_match():
    assert _params(MyceliumKV.__init__)["index"].default == "auto"
    assert _params(MyceliumKV.__init__)["compact_codec"].default is None
    assert AUTO_INDEX_THRESHOLD == 50_000
    auto_text = API_DOC.split("`auto` stays exact", 1)[1].split("\n\n", 1)[0]
    assert "50,000" in auto_text

    store = MyceliumKV.__new__(MyceliumKV)
    store.index_mode = "auto"
    store.dim = 8
    store._vectors = [None] * 50_000
    assert store._resolved_index_name() == "e8ivf"
    store._vectors = [None] * 49_999
    assert store._resolved_index_name() == "flat"
    store._vectors = [None] * 50_000
    store.dim = 4
    assert store._resolved_index_name() == "ivf"
    store.dim = 6
    assert store._resolved_index_name() == "flat"

    with pytest.raises(ValueError) as error:
        MyceliumKV(dim=8, index="bogus")
    for value in ("auto", "flat", "d4", "d4pq", "e8pq", "ivf", "e8ivf", "graph"):
        assert f"`{value}`" in API_DOC
        assert value in str(error.value)
        dim = 4 if value == "d4" else 8
        assert MyceliumKV(dim=dim, index=value).index_name == (
            "flat" if value == "auto" else value
        )

    assert set(CODECS) == {
        "packed-d4",
        "packed-e8",
        "scalar-int8",
        "packed-residual-e8",
        "packed-residual-e8-hp",
        "packed-residual-e8-e8",
    }
    for name in CODECS:
        assert f"`{name}`" in API_DOC
    assert MyceliumKV(dim=12, compact=True).compact_codec == "packed-d4"
    assert MyceliumKV(dim=8, compact=True).compact_codec == "packed-residual-e8"
    with pytest.raises(ValueError):
        MyceliumKV(dim=10, compact=True)


def test_documented_lane_and_search_options_match():
    select = _params(LaneSelector.select)
    for option in ("include_high_recall", "near_exact", "min_recall", "kernel"):
        assert option in select, f"select_lane lacks documented option {option}"
        assert f"`{option}" in API_DOC
    assert select["include_high_recall"].default is False
    assert select["near_exact"].default is False
    assert select["min_recall"].default is None
    assert select["kernel"].default is None
    assert NEAR_EXACT_RECALL == 0.999
    assert set(HIGH_RECALL_KERNELS) == {"e8-hp", "e8-e8"}

    search = _params(MyceliumDB.search)
    for option in ("where", "source"):
        assert option in search
        assert f"`{option}" in API_DOC
    for option in ("nprobe", "candidates", "probes"):
        assert option in INDEX_KWARG_NAMES
        assert f"`{option}`" in API_DOC


def test_documented_config_names_and_defaults_match():
    kv = _params(MyceliumKV.__init__)
    for option, default in (
        ("index", "auto"),
        ("persist_index", True),
        ("persist_q8", True),
        ("snapshot_compresslevel", 6),
        ("fit_policy", "warn"),
        ("lane_visibility", "public"),
        ("compact_codec", None),
    ):
        assert option in kv, f"MyceliumKV lacks documented option {option}"
        assert kv[option].default == default, option
        assert f"`{option}" in DB_DOC or option == "compact_codec"
    assert "readonly" in _params(MyceliumDB.__init__)
    assert "readonly" in _params(open_collection)
    assert _params(open_collection)["readonly"].default is False
    assert "50,000" in DB_DOC

    for value in ("ignore", "warn", "refit", "error"):
        assert MyceliumKV(dim=8, fit_policy=value).fit_policy == value
        assert f'"{value}"' in DB_DOC
    with pytest.raises(ValueError):
        MyceliumKV(dim=8, fit_policy="other")
    for level in (0, 6, 9):
        assert MyceliumKV(dim=8, snapshot_compresslevel=level).snapshot_compresslevel == level
    for level in (-1, 10):
        with pytest.raises(ValueError):
            MyceliumKV(dim=8, snapshot_compresslevel=level)

    for cls in (D4IVFPQIndex, E8IVFPQIndex):
        index = cls(8)
        assert index.adaptive_nprobe is None
        assert index.adaptive_extra == 2
    assert "`adaptive_nprobe`" in DB_DOC and "`adaptive_extra`" in DB_DOC
    assert "default stays fixed nprobe" in DB_DOC

    assert _defaults(MyceliumDB.refit)["vectors"] is None
    assert _defaults(MyceliumDB.restore)["overwrite"] is False
    assert _defaults(MyceliumDB.import_portable)["overwrite"] is False
    export = _params(MyceliumDB.export_portable)
    for option in ("release_lane", "sort_keys", "timestamps", "format"):
        assert option in export, option
        assert f"`{option}" in DB_DOC or f"{option}=" in DB_DOC, option
    assert export["format"].default == "mycs3"
    assert "default `mycs3`" in DB_DOC
    for fn in (MyceliumDB.update, MyceliumDB.update_where, MyceliumDB.update_range):
        assert "merge_payload" in _params(fn), fn
    assert "`merge_payload=" in DB_DOC


def test_db_doc_classes_and_methods_exist():
    classes = set()
    for span in _inline_code(DB_DOC):
        match = re.match(r"(?:mycelium\.)?([A-Z][a-z][A-Za-z0-9]*)(?:[.\s(]|$)", span)
        if match:
            classes.add(match.group(1))
    for name in classes - {"True"}:
        if hasattr(builtins, name):
            continue
        assert hasattr(mycelium, name) or hasattr(mycelium.store, name), (
            f"docs/DB.md names missing class {name}"
        )
    for name in (
        "acknowledge_repair",
        "backup",
        "build_payload_index",
        "clear",
        "close",
        "compare_and_set",
        "compact",
        "count",
        "delete",
        "delete_if",
        "delete_many",
        "delete_prefix",
        "delete_where",
        "export_portable",
        "flush",
        "get",
        "get_many",
        "import_portable",
        "items",
        "keys",
        "payload_index_stats",
        "plan_filter",
        "put",
        "put_many",
        "refit",
        "restore",
        "scan",
        "scan_view",
        "search",
        "search_batch",
        "search_with_budget",
        "stats",
        "update",
        "update_where",
        "verify",
        "write_batch",
    ):
        assert hasattr(MyceliumDB, name), f"docs/DB.md names missing method {name}"
        assert name in DB_DOC, name
    for dunder in ("__iter__", "__contains__", "__len__", "__getitem__"):
        assert hasattr(MyceliumDB, dunder)
        assert dunder in DB_DOC


def test_documented_fit_and_verify_fields_exist(tmp_path):
    path = tmp_path / "api.npz"
    with MyceliumDB.open(
        path, dim=8, compact=True, auto_flush=False, log=False, fsync=False
    ) as db:
        db.put("a", [1, 0, 0, 0, 0, 0, 0, 0], {})
        stats = db.stats()
        report = db.verify()
        for field in (
            "fit_generation",
            "fit_sha256",
            "fit_basis",
            "saturation",
            "reconstruction",
            "lane_visibility",
            "payload_index",
        ):
            assert field in stats, field
            assert field in DB_DOC, field
        for field in (
            "fit_generation",
            "fit_sha256",
            "fit_basis",
            "saturation",
            "reconstruction",
        ):
            assert field in report, field
        assert hasattr(db, "acknowledge_repair")
        assert "`acknowledge_repair()`" in DB_DOC
