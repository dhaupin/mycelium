"""EFI is a closed typed-function surface, not eval."""

from __future__ import annotations

import pytest

from mycelium_ext.srv import (
    SRV_CONTRACT_VERSION,
    SrvError,
    SrvFunction,
    SrvRegistry,
    builtin_registry,
)


class _Backend:
    def count(self, **kwargs):
        return 3

    def stats(self):
        return {"store": "open"}


def test_builtin_registry_has_typed_functions():
    registry = builtin_registry()
    assert SRV_CONTRACT_VERSION == 1
    assert registry.names() == ["echo", "l2_topk"]
    manifest = registry.manifest()
    assert [item["name"] for item in manifest] == ["echo", "l2_topk"]
    assert manifest[1]["input_schema"]["required"] == ["query", "rows"]


def test_l2_topk_golden_vector():
    registry = builtin_registry()
    result = registry.call(
        "l2_topk",
        {"query": [0, 0], "rows": [[1, 0], [0, 2]], "k": 2},
    )
    assert result == {"indices": [0, 1], "distances": [1.0, 4.0]}


def test_backend_functions_are_available_when_bound():
    registry = builtin_registry(_Backend())
    assert registry.call("count", {}) == {"count": 3}
    assert registry.call("store_stats", {}) == {"store": "open"}


def test_reserved_names_are_never_callable():
    registry = builtin_registry()
    for name in ("eval", "exec", "system", "run", "include", "require"):
        with pytest.raises(SrvError) as error:
            registry.call(name, {})
        assert error.value.code == "EFI_FORBIDDEN"
        assert error.value.status == 403


def test_unknown_and_bad_arguments_are_typed_errors():
    registry = builtin_registry()
    with pytest.raises(SrvError) as error:
        registry.call("missing", {})
    assert (error.value.code, error.value.status) == ("EFI_NOT_FOUND", 404)

    with pytest.raises(SrvError) as error:
        registry.call("l2_topk", {"query": [0, 0], "rows": []})
    assert (error.value.code, error.value.status) == ("EFI_BAD_ARGUMENT", 400)


def test_registry_rejects_duplicate_invalid_and_reserved_registration():
    registry = SrvRegistry()
    function = SrvFunction("echo", "echo", lambda args: args)
    registry.register(function)
    with pytest.raises(ValueError, match="already registered"):
        registry.register(function)
    with pytest.raises(ValueError, match="invalid srv function name"):
        registry.register(SrvFunction("Bad Name", "bad", lambda args: args))
    with pytest.raises(ValueError, match="reserved srv function name"):
        registry.register(SrvFunction("eval", "bad", lambda args: args))
