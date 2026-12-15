"""The SQL package is retired; its modules live in the adapter and connector families."""

from __future__ import annotations

import importlib.util


def test_old_sql_package_is_gone():
    assert importlib.util.find_spec("mycelium.sql") is None


def test_sql_family_homes_are_importable():
    assert importlib.util.find_spec("mycelium.adapters.sql.executor") is not None
    assert importlib.util.find_spec("mycelium.adapters.sql.planner") is not None
    assert importlib.util.find_spec("mycelium.connectors.sql.pgwire_server") is not None
    assert importlib.util.find_spec("mycelium.connectors.sql.mysql_wire_server") is not None
    assert importlib.util.find_spec("mycelium.connectors.sql.__main__") is not None
