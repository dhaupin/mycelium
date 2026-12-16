"""The SQL package is retired; its modules live in the adapter and connector families."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path


def test_old_sql_package_is_gone():
    assert importlib.util.find_spec("mycelium.sql") is None


def test_sql_family_homes_are_importable():
    assert importlib.util.find_spec("mycelium_ext.adapters.sql.executor") is not None
    assert importlib.util.find_spec("mycelium_ext.adapters.sql.planner") is not None
    assert importlib.util.find_spec("mycelium_ext.connectors.sql.pgwire_server") is not None
    assert importlib.util.find_spec("mycelium_ext.connectors.sql.mysql_wire_server") is not None
    assert importlib.util.find_spec("mycelium_ext.connectors.sql.__main__") is not None


def test_extension_surfaces_are_not_core_submodules():
    assert importlib.util.find_spec("mycelium.adapters") is None
    assert importlib.util.find_spec("mycelium.connectors") is None
    assert importlib.util.find_spec("mycelium.srv") is None
    assert importlib.util.find_spec("mycelium.http_api") is None
    assert importlib.util.find_spec("mycelium.http_replicas") is None


def test_core_import_does_not_load_extensions():
    root = Path(__file__).resolve().parent.parent
    for module in ("mycelium", "mycelium.cli"):
        subprocess.run(
            [
                sys.executable,
                "-c",
                f"import sys, {module}; assert 'mycelium_ext' not in sys.modules",
            ],
            cwd=root,
            check=True,
        )


def test_extension_package_exposes_the_three_surfaces():
    import mycelium_ext

    assert mycelium_ext.ADAPTERS
    assert mycelium_ext.CONNECTORS
    assert mycelium_ext.builtin_registry().manifest()
