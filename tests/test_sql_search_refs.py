"""Internal vector-search reads skip payload copies at SQL and wrapper boundaries."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(path, *, dim=2, compact=False):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=compact,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _seed(db, count=40, dim=2):
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = [
        [float(index % 5), float((index // 5) % 3)]
        + [
            float(((index + offset) % 7) - 3) / 4.0
            for offset in range(dim - 2)
        ]
        for index in range(count)
    ]
    payloads = [
        {
            "bucket": f"b{index % 3}",
            "n": index,
            "s": f"s{index}",
            "meta": {"tags": [f"t{index}"]},
            "values": [index, index + 1],
        }
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.flush()
    return vectors, payloads


def _stored_payload(db, key):
    return db.store._payloads[db.store._key_to_id[key]]


def _explain_without_latency(explain):
    data = explain.to_dict()
    data.pop("latency_ms")
    return data


def test_internal_search_refs_match_public_outputs_without_copying(
    tmp_path,
):
    db = _open(tmp_path / "search-refs.npz")
    try:
        _seed(db)
        query = [1.0, 0.0]
        expected_keys = ["k001", "k016", "k031", "k000", "k002"]

        public = db.search(query, k=5)
        internal = db._search_refs(query, k=5)
        assert [match.key for match in internal] == [
            match.key for match in public
        ]
        assert [match.key for match in internal] == expected_keys
        assert [match.distance for match in internal] == [
            match.distance for match in public
        ]
        assert [match.payload for match in internal] == [
            match.payload for match in public
        ]
        for match in internal:
            assert match.payload is _stored_payload(db, match.key)
        for match in public:
            assert match.payload is not _stored_payload(db, match.key)
        public[0].payload["meta"]["tags"].append("changed")
        assert _stored_payload(db, public[0].key)["meta"] == {
            "tags": [f"t{int(public[0].key[1:])}"]
        }

        public_filtered = db.search(
            query, k=4, where={"bucket": "b1"}
        )
        internal_filtered = db._search_refs(
            query, k=4, where={"bucket": "b1"}
        )
        assert [match.key for match in internal_filtered] == [
            match.key for match in public_filtered
        ]
        assert [match.payload for match in internal_filtered] == [
            match.payload for match in public_filtered
        ]
        assert all(
            match.payload["bucket"] == "b1"
            for match in internal_filtered
        )
        assert all(
            match.payload is _stored_payload(db, match.key)
            for match in internal_filtered
        )

        store_keys = ["k001", "k006", "k012"]
        public_nearest = db.store.nearest(query, k=3, keys=store_keys)
        internal_nearest = db.store._nearest_refs(
            query, k=3, keys=store_keys
        )
        assert [match.key for match in internal_nearest] == [
            match.key for match in public_nearest
        ]
        assert [match.distance for match in internal_nearest] == [
            match.distance for match in public_nearest
        ]
        assert all(
            match.payload is _stored_payload(db, match.key)
            for match in internal_nearest
        )

        public_budget = db.search_with_budget(
            query, k=4, where={"bucket": "b0"}
        )
        internal_budget = db._search_with_budget_refs(
            query, k=4, where={"bucket": "b0"}
        )
        assert [match.key for match in internal_budget.matches] == [
            match.key for match in public_budget.matches
        ]
        assert [match.distance for match in internal_budget.matches] == [
            match.distance for match in public_budget.matches
        ]
        assert [match.payload for match in internal_budget.matches] == [
            match.payload for match in public_budget.matches
        ]
        assert _explain_without_latency(
            internal_budget.explain
        ) == _explain_without_latency(public_budget.explain)
        for match in internal_budget.matches:
            assert match.payload is _stored_payload(db, match.key)
        for match in public_budget.matches:
            assert match.payload is not _stored_payload(db, match.key)
        public_budget.matches[0].payload["meta"]["tags"].append("changed")
        assert _stored_payload(
            db, public_budget.matches[0].key
        )["meta"] == {
            "tags": [f"t{int(public_budget.matches[0].key[1:])}"]
        }
    finally:
        db.close()


def test_codes_search_refs_do_not_clone_payloads(tmp_path):
    path = tmp_path / "codes-refs.npz"
    db = _open(path, dim=8, compact=True)
    try:
        _seed(db, dim=8)
    finally:
        db.close()
    with MyceliumDB.open(path, readonly=True) as reader:
        query = [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        public = reader.search_with_budget(
            query, k=3, budget={"source": "codes"}
        )
        internal = reader._search_with_budget_refs(
            query, k=3, budget={"source": "codes"}
        )
        assert [match.key for match in internal.matches] == [
            match.key for match in public.matches
        ]
        assert [match.distance for match in internal.matches] == [
            match.distance for match in public.matches
        ]
        assert [match.payload for match in internal.matches] == [
            match.payload for match in public.matches
        ]
        assert _explain_without_latency(
            internal.explain
        ) == _explain_without_latency(public.explain)
        for match in internal.matches:
            assert match.payload is _stored_payload(reader, match.key)
        for match in public.matches:
            assert match.payload is not _stored_payload(reader, match.key)
        public.matches[0].payload["meta"]["tags"].append("changed")
        assert _stored_payload(
            reader, public.matches[0].key
        )["meta"] == {
            "tags": [f"t{int(public.matches[0].key[1:])}"]
        }


def _engine_db(tmp_path, name="sql-search-refs.npz"):
    db = _open(tmp_path / name)
    _seed(db, count=24)
    catalog = Catalog.from_store(db, table="t", key="id", vector="v")
    return db, catalog, Engine(db, catalog)


def test_sql_vector_search_refuses_public_copy_boundaries(tmp_path):
    db, _catalog, engine = _engine_db(tmp_path)
    try:
        store = db.store

        def refuse(*args, **kwargs):
            raise AssertionError("SQL used a public copy boundary")

        db.search_with_budget = refuse
        db.search = refuse
        db.get = refuse
        db.get_many = refuse
        db.scan = refuse
        store.get = refuse
        store.nearest = refuse
        store.payload_for_key = refuse
        store.iter_payloads = refuse

        query = [[1.0, 0.0]]
        plain = engine.execute(
            "SELECT id, meta, values FROM t "
            "ORDER BY v <-> $1 LIMIT 4",
            query,
        )
        assert len(plain.rows) == 4
        key = plain.rows[0][0]
        number = int(key[1:])
        plain.rows[0][1]["tags"].append("changed")
        plain.rows[0][2].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t WHERE id = $1",
            [key],
        ).rows == (({"tags": [f"t{number}"]}, [number, number + 1]),)

        filtered = engine.execute(
            "SELECT id, bucket, meta, values FROM t "
            "WHERE bucket = 'b1' ORDER BY v <-> $1 LIMIT 3",
            query,
        )
        assert len(filtered.rows) == 3
        assert all(row[1] == "b1" for row in filtered.rows)
        key = filtered.rows[0][0]
        number = int(key[1:])
        filtered.rows[0][2]["tags"].append("changed")
        filtered.rows[0][3].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t WHERE id = $1",
            [key],
        ).rows == (({"tags": [f"t{number}"]}, [number, number + 1]),)

        joined = engine.execute(
            "SELECT a.id, b.meta, b.values FROM t a JOIN t b "
            "ON a.id = b.id ORDER BY a.v <-> $1 LIMIT 3",
            query,
        )
        assert len(joined.rows) == 3
        key = joined.rows[0][0]
        number = int(key[1:])
        joined.rows[0][1]["tags"].append("changed")
        joined.rows[0][2].append(999)
        assert engine.execute(
            "SELECT meta, values FROM t WHERE id = $1",
            [key],
        ).rows == (({"tags": [f"t{number}"]}, [number, number + 1]),)
    finally:
        db.close()


class _Wrapper:
    def __init__(self, db):
        self._wrapped = db

    def __len__(self):
        return len(self._wrapped)

    def __getattr__(self, name):
        return getattr(self._wrapped, name)


def test_non_myceliumdb_wrapper_uses_internal_reads(tmp_path):
    db = _open(tmp_path / "wrapper.npz")
    try:
        _seed(db, count=20)
        wrapper = _Wrapper(db)

        def refuse(*args, **kwargs):
            raise AssertionError("wrapper used a public copy boundary")

        wrapper.get = refuse
        wrapper.get_many = refuse
        wrapper.scan = refuse
        wrapper.search = refuse
        wrapper.search_with_budget = refuse
        catalog = Catalog.from_store(
            wrapper, table="t", key="id", vector="v"
        )
        engine = Engine(wrapper, catalog)
        query = [[1.0, 0.0]]
        rows = engine.execute(
            "SELECT id, n, meta FROM t "
            "ORDER BY v <-> $1 LIMIT 3",
            query,
        ).rows
        assert len(rows) == 3
        assert rows[0][0] == "k001"
        scanned = engine.execute(
            "SELECT id, n FROM t WHERE bucket = 'b1' ORDER BY id LIMIT 3"
        ).rows
        assert scanned == (("k001", 1), ("k004", 4), ("k007", 7))
        joined = engine.execute(
            "SELECT a.id, b.n FROM t a JOIN t b ON a.id = b.id "
            "ORDER BY a.v <-> $1 LIMIT 2",
            query,
        ).rows
        assert joined == (("k001", 1), ("k016", 16))
    finally:
        db.close()


def test_transaction_sql_uses_internal_reads_and_overlay(tmp_path):
    db = _open(tmp_path / "tx-search-refs.npz")
    try:
        _seed(db, count=8)
        catalog = Catalog.from_store(
            db, table="t", key="id", vector="v"
        )
        tx = db.transaction()
        staged_payload = {
            "bucket": "b1",
            "n": 222,
            "s": "staged",
            "meta": {"tags": ["tx"]},
            "values": [222, 223],
        }
        new_payload = {
            "bucket": "b0",
            "n": 909,
            "s": "new",
            "meta": {"tags": ["new"]},
            "values": [909, 910],
        }
        tx.put("k002", [0.0, 1.0], staged_payload)
        tx.put("k009", [0.0, 1.0], new_payload)
        tx.delete("k001")
        engine = Engine(tx, catalog)
        queries = [
            (
                "SELECT id, n, meta, values FROM t "
                "ORDER BY v <-> $1 LIMIT 4",
                [[0.0, 1.0]],
            ),
            (
                "SELECT id, n FROM t WHERE bucket = 'b1' "
                "ORDER BY v <-> $1 LIMIT 4",
                [[0.0, 1.0]],
            ),
            (
                "SELECT id, n FROM t WHERE id IN "
                "('k001', 'k002', 'k009', 'missing') ORDER BY id",
                None,
            ),
            (
                "SELECT id, n FROM t WHERE id >= 'k006' ORDER BY id",
                None,
            ),
            (
                "SELECT a.id, b.n, b.meta, b.values FROM t a "
                "JOIN t b ON a.id = b.id "
                "ORDER BY a.v <-> $1 LIMIT 3",
                [[0.0, 1.0]],
            ),
        ]
        expected = [
            engine.execute(sql, params).rows
            for sql, params in queries
        ]
        search_rows = expected[0]
        assert [row[0] for row in search_rows] == [
            "k002", "k005", "k009", "k000"
        ]
        assert search_rows[0][1] == 222
        assert [row[0] for row in expected[1]] == [
            "k002", "k007", "k004"
        ]
        assert expected[2] == (
            ("k002", 222), ("k009", 909)
        )
        assert expected[3] == (
            ("k006", 6), ("k007", 7), ("k009", 909)
        )
        assert [row[0] for row in expected[4]] == [
            "k002", "k005", "k009"
        ]
        assert engine.execute("SELECT count(*) FROM t").rows == ((8,),)

        def refuse(*args, **kwargs):
            raise AssertionError("transaction used a public copy boundary")

        for name in ("get", "scan", "search", "search_with_budget"):
            setattr(tx, name, refuse)
        db.get = refuse
        db.get_many = refuse
        db.scan = refuse
        db.search = refuse
        db.search_with_budget = refuse
        db.store.get = refuse
        db.store.nearest = refuse
        db.store.payload_for_key = refuse
        db.store.iter_payloads = refuse

        for (sql, params), rows in zip(queries, expected):
            result = engine.execute(sql, params)
            assert result.rows == rows
        result = engine.execute(queries[0][0], queries[0][1])
        result.rows[0][2]["tags"].append("changed")
        result.rows[0][3].append(999)
        assert tx._operations["k002"][2]["meta"] == {"tags": ["tx"]}
        assert tx._operations["k002"][2]["values"] == [222, 223]
        assert "k009" in tx
        assert _stored_payload(db, "k003")["meta"] == {"tags": ["t3"]}

        updated = engine.execute(
            "UPDATE t SET n = 333 WHERE id = 'k002' "
            "RETURNING id, n, meta, values"
        )
        assert updated.rows[0][0:2] == ("k002", 333)
        updated.rows[0][2]["tags"].append("changed")
        updated.rows[0][3].append(999)
        assert tx._operations["k002"][2]["n"] == 333
        assert tx._operations["k002"][2]["meta"] == {"tags": ["tx"]}
        assert tx._operations["k002"][2]["values"] == [222, 223]
        tx.rollback()
    finally:
        db.close()
