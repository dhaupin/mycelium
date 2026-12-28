"""T458+T459 integration: transaction UPDATE/DELETE uses filtered fast scan."""

from __future__ import annotations

import hashlib
import json

from mycelium.transactions import Transaction
from mycelium_ext.connectors import get_connector


def _open(path):
    session = get_connector("embedded").connect(path, dim=2)
    session.execute(
        "CREATE TABLE docs (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, "
        "n INTEGER NOT NULL, price REAL NOT NULL, s TEXT NOT NULL)"
    )
    for start in range(0, 120, 40):
        values = ", ".join(
            f"({index}, 't{index % 5}', {index % 10}, {index * 0.25}, "
            f"'name{index % 10}')"
            for index in range(start, start + 40)
        )
        session.execute(
            "INSERT INTO docs (id, tenant, n, price, s) VALUES " + values
        )
    session.db.build_payload_index()
    return session


def _state(session) -> str:
    rows = session.query("SELECT * FROM docs ORDER BY id").rows
    return hashlib.sha256(
        json.dumps([list(row) for row in rows], default=str).encode()
    ).hexdigest()


def test_transaction_write_pushdown_uses_filtered_fast_scan(tmp_path, monkeypatch):
    fast = _open(tmp_path / "fast.npz")
    full = _open(tmp_path / "full.npz")
    try:
        calls = []
        original_fast_scan = Transaction._fast_scan_page

        def spy(self, **kwargs):
            calls.append(kwargs.get("predicate") is not None)
            return original_fast_scan(self, **kwargs)

        monkeypatch.setattr(Transaction, "_fast_scan_page", spy)
        full.engine._write_pushdown = lambda *args, **kwargs: (None, None)
        statements = (
            (
                "UPDATE docs SET price = price + 1.0 "
                "WHERE tenant = ? AND n = ?",
                ("t4", 4),
            ),
            (
                "DELETE FROM docs WHERE tenant = ? AND n = ?",
                ("t4", 4),
            ),
        )
        for session in (fast, full):
            session.execute("BEGIN")
            session.execute(
                "INSERT INTO docs (id, tenant, n, price, s) "
                "VALUES (999, 't4', 4, 1.0, 'staged')"
            )
            for statement, params in statements:
                session.execute(statement, params)
            session.execute("COMMIT")
        # Fast update and delete pass an exact filter into the transaction scan;
        # the forced-full-scan session passes no filter.
        assert calls[:2] == [True, True]
        assert calls[2:] == [False, False]
        assert _state(fast) == _state(full)
        assert fast.db.verify()["payload_index_ok"] is True
    finally:
        fast.close()
        full.close()


def test_transaction_select_pushdown_after_staged_writes(tmp_path, monkeypatch):
    fast = _open(tmp_path / "fast-select.npz")
    full = _open(tmp_path / "full-select.npz")
    try:
        sql = "SELECT id, tenant, n, price FROM docs WHERE tenant = ? AND n = ? ORDER BY id"
        params = ("t4", 4)
        rows_by_session = {}
        for session in (fast, full):
            session.execute("BEGIN")
            session.execute(
                "INSERT INTO docs (id, tenant, n, price, s) "
                "VALUES (998, 't4', 4, 7.0, 'staged')"
            )
            session.execute(
                "UPDATE docs SET price = price + 0.5 WHERE id = 24"
            )
            session.execute("DELETE FROM docs WHERE id = 4")
            matrix = session.db.store._vector_matrix
            if session is full:
                session.db.store._vector_matrix = None
            try:
                rows_by_session[session] = session.query(sql, params).rows
            finally:
                if session is full:
                    session.db.store._vector_matrix = matrix
            session.execute("COMMIT")
        fast_rows = rows_by_session[fast]
        full_rows = rows_by_session[full]
        assert fast_rows == full_rows
        assert (24, "t4", 4, 6.5) in fast_rows
        assert (998, "t4", 4, 7.0) in fast_rows
        assert all(row[0] != 4 for row in fast_rows)
        assert len(fast_rows) == 12
        assert _state(fast) == _state(full)
    finally:
        fast.close()
        full.close()
