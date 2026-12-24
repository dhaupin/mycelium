#!/usr/bin/env python3
"""One-command codec pilot readiness gate.

Combines the scaffold package check, golden fixture verification, Python/Node
parity, adversarial fail-closed checks, registry compatibility, and repository
docs check into one local command. It never executes fixture commands, URLs, or
submission JSON. The package adapter is imported from the explicit ``--package``
directory only because that package is the code under test.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCHEMA = "mycelium-codec-pilot@1"
NODE_SCHEMA = "mycelium-codec-pilot-node@1"
GOLDEN_SCHEMA = "mycelium-codec-golden@1"
PARITY_SCHEMA = "mycelium-codec-parity@1"
REQUIRED_FILES = (
    "python_codec.py",
    "test_codec_starter.py",
    "node_adapter.mjs",
    "golden.json",
    "README.md",
)
TOLERANCE = 1e-5
FIT_TOLERANCE = 1e-6


def _reject_constant(value: str):
    raise ValueError(f"fixture has a non-finite JSON constant: {value}")


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)


def _close(got: float, want: float, tolerance: float) -> bool:
    return math.isfinite(got) and abs(got - want) <= tolerance * max(1.0, abs(want))


def _check_record(name: str, ok: bool, detail: str = "", **extra) -> dict:
    record = {"name": name, "ok": bool(ok), "detail": detail}
    record.update(extra)
    return record


def _package_files(package: Path) -> tuple[dict, list[str]]:
    errors: list[str] = []
    details: dict = {"files": {}}
    if not package.exists() or not package.is_dir():
        return _check_record("package_files", False, f"package directory not found: {package}", errors=["package directory not found"]), errors
    resolved = package.resolve()
    for filename in REQUIRED_FILES:
        path = package / filename
        if not path.exists():
            errors.append(f"missing required file: {filename}")
            continue
        if path.is_symlink():
            errors.append(f"required file must not be a symlink: {filename}")
            continue
        try:
            path.resolve().relative_to(resolved)
        except ValueError:
            errors.append(f"required file escapes package directory: {filename}")
            continue
        if not path.is_file():
            errors.append(f"required path is not a file: {filename}")
            continue
        details["files"][filename] = path.stat().st_size
        if filename != "golden.json" and path.stat().st_size == 0:
            errors.append(f"required file is empty: {filename}")
    ok = not errors
    return _check_record(
        "package_files",
        ok,
        "all required package files are present and contained" if ok else "; ".join(errors),
        errors=errors,
        **details,
    ), errors


def _load_package_codec(package: Path):
    module_path = package / "python_codec.py"
    if not module_path.is_file() or module_path.is_symlink():
        raise ValueError("python_codec.py is missing or is a symlink")
    unique = f"mycelium_pilot_{abs(hash(str(module_path.resolve())))}"
    spec = importlib.util.spec_from_file_location(unique, module_path)
    if spec is None or spec.loader is None:
        raise ValueError("cannot load python_codec.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(unique, None)
    codec_id = getattr(module, "CODEC_ID", None)
    if not isinstance(codec_id, str) or not codec_id:
        raise ValueError("python_codec.py must define a non-empty CODEC_ID")
    dim_multiple = getattr(module, "DIM_MULTIPLE", None)
    if isinstance(dim_multiple, bool) or not isinstance(dim_multiple, int) or dim_multiple < 1:
        raise ValueError("python_codec.py must define a positive integer DIM_MULTIPLE")
    classes = []
    for value in vars(module).values():
        if isinstance(value, type) and getattr(value, "codec_id", None) == codec_id:
            if value.__module__ == module.__name__:
                classes.append(value)
    if len(classes) != 1:
        raise ValueError(
            "python_codec.py must define exactly one class whose codec_id matches CODEC_ID"
        )
    return module, classes[0], codec_id, dim_multiple


def _python_contract(codec_cls, codec_id: str, golden_file: Path) -> dict:
    errors: list[str] = []
    detail: dict = {"codec_id": codec_id}
    try:
        from mycelium.store.codec_registry import validate_codec
    except Exception as error:  # pragma: no cover - environment guard
        errors.append(f"cannot import codec registry: {error}")
        return _check_record("python_contract", False, errors[0], errors=errors)
    try:
        fixture = _load_json(golden_file)
        first = fixture["cases"][0]
        dim = int(first["manifest"]["dim"])
    except Exception as error:
        errors.append(f"cannot read first golden dimension: {error}")
        return _check_record("python_contract", False, errors[0], errors=errors)
    try:
        codec = codec_cls(dim)
        report = validate_codec(codec)
        if report.get("codec") != codec_id:
            errors.append("validate_codec returned a different codec id")
        if not isinstance(report.get("roundtrip_mse"), (int, float)) or not math.isfinite(
            float(report["roundtrip_mse"])
        ):
            errors.append("validate_codec roundtrip_mse must be finite")
        if codec.nbytes != dim:
            errors.append(f"codec nbytes {codec.nbytes} does not match dim {dim}")
        detail["roundtrip_mse"] = report.get("roundtrip_mse")
    except Exception as error:
        errors.append(f"validate_codec failed: {error}")
    return _check_record(
        "python_contract",
        not errors,
        "codec satisfies validate_codec" if not errors else "; ".join(errors),
        errors=errors,
        **detail,
    )


def _starter_tests(package: Path, timeout: int = 120) -> dict:
    errors: list[str] = []
    env = dict(os.environ)
    old_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + old_path if old_path else "")
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "test_codec_starter.py"],
            cwd=package,
            env=env,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        errors.append(f"starter tests timed out after {timeout}s")
        return _check_record("starter_tests", False, errors[0], errors=errors)
    except OSError as error:
        errors.append(f"cannot run starter tests: {error}")
        return _check_record("starter_tests", False, errors[0], errors=errors)
    output = (completed.stdout + completed.stderr).strip()
    tail = "\n".join(output.splitlines()[-8:])
    if completed.returncode != 0:
        errors.append(f"starter tests failed with exit {completed.returncode}")
    if "skipped" in output:
        errors.append("starter tests contain skipped tests")
    return _check_record(
        "starter_tests",
        not errors,
        "starter contract tests passed without skips" if not errors else "; ".join(errors),
        errors=errors,
        exit_code=completed.returncode,
        output_tail=tail,
    )


def _golden_fixture(codec_cls, codec_id: str, dim_multiple: int, golden_file: Path) -> dict:
    import numpy as np

    errors: list[str] = []
    details: dict = {"cases": 0, "vectors": 0}
    try:
        fixture = _load_json(golden_file)
    except Exception as error:
        errors.append(f"cannot read golden fixture: {error}")
        return _check_record("golden_fixture", False, errors[0], errors=errors)
    if not isinstance(fixture, dict) or fixture.get("schema") != GOLDEN_SCHEMA:
        errors.append(f"golden fixture schema must be {GOLDEN_SCHEMA}")
        return _check_record("golden_fixture", False, errors[0], errors=errors)
    cases = fixture.get("cases")
    if not isinstance(cases, list) or not cases:
        errors.append("golden fixture must contain at least one case")
        return _check_record("golden_fixture", False, errors[0], errors=errors)
    details["cases"] = len(cases)

    for case_index, case in enumerate(cases):
        if not isinstance(case, dict):
            errors.append(f"case {case_index} must be an object")
            continue
        case_name = case.get("name") if isinstance(case.get("name"), str) else f"case-{case_index}"
        manifest = case.get("manifest")
        if not isinstance(manifest, dict):
            errors.append(f"{case_name}: manifest must be an object")
            continue
        if manifest.get("codec") != codec_id:
            errors.append(
                f"{case_name}: manifest codec {manifest.get('codec')!r} does not match {codec_id!r}"
            )
            continue
        dim = manifest.get("dim")
        if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
            errors.append(f"{case_name}: manifest dim must be positive integer")
            continue
        if dim % dim_multiple:
            errors.append(f"{case_name}: dim {dim} is not a multiple of {dim_multiple}")
            continue
        if manifest.get("code_nbytes") is not None and int(manifest["code_nbytes"]) != dim:
            errors.append(f"{case_name}: manifest code_nbytes must equal dim")
            continue
        center = manifest.get("center")
        scale = manifest.get("scale")
        if (
            not isinstance(center, list)
            or not isinstance(scale, list)
            or len(center) != dim
            or len(scale) != dim
        ):
            errors.append(f"{case_name}: manifest center and scale must have length {dim}")
            continue
        try:
            center_array = np.asarray(center, dtype=float)
            scale_array = np.asarray(scale, dtype=float)
        except Exception as error:
            errors.append(f"{case_name}: invalid center/scale arrays: {error}")
            continue
        if not np.isfinite(center_array).all() or not np.isfinite(scale_array).all():
            errors.append(f"{case_name}: manifest center and scale must be finite")
            continue
        if np.any(scale_array <= 0):
            errors.append(f"{case_name}: manifest scale must be positive")
            continue
        vectors = case.get("vectors")
        codes_hex = case.get("codes_hex")
        decoded_hex = case.get("decoded_hex")
        if not isinstance(vectors, list) or not vectors:
            errors.append(f"{case_name}: vectors must be a non-empty array")
            continue
        if (
            not isinstance(codes_hex, list)
            or not isinstance(decoded_hex, list)
            or not (len(vectors) == len(codes_hex) == len(decoded_hex))
        ):
            errors.append(f"{case_name}: vectors, codes_hex, and decoded_hex must have equal length")
            continue
        try:
            codec = codec_cls(dim)
        except Exception as error:
            errors.append(f"{case_name}: constructor failed: {error}")
            continue

        fit_vectors = case.get("fit_vectors")
        if isinstance(fit_vectors, list) and fit_vectors:
            try:
                fit_array = np.asarray(fit_vectors, dtype=float)
                if fit_array.ndim != 2 or fit_array.shape[1] != dim or not np.isfinite(fit_array).all():
                    raise ValueError("fit_vectors must be a finite (N, dim) array")
                codec.fit(fit_array)
                got_center, got_scale = codec.fit_arrays()
                if not np.allclose(got_center, center_array, rtol=FIT_TOLERANCE, atol=1e-7):
                    errors.append(f"{case_name}: fitted center differs from manifest")
                if not np.allclose(got_scale, scale_array, rtol=FIT_TOLERANCE, atol=1e-12):
                    errors.append(f"{case_name}: fitted scale differs from manifest")
            except Exception as error:
                errors.append(f"{case_name}: fit check failed: {error}")
                continue
        else:
            try:
                codec.load_fit(manifest)
            except Exception as error:
                errors.append(f"{case_name}: load_fit failed: {error}")
                continue

        for index, (vector, code_hex, decoded_hex_value) in enumerate(
            zip(vectors, codes_hex, decoded_hex)
        ):
            details["vectors"] += 1
            if not isinstance(vector, list) or len(vector) != dim:
                errors.append(f"{case_name}: vector {index} must have {dim} coordinates")
                continue
            if not np.isfinite(np.asarray(vector, dtype=float)).all():
                errors.append(f"{case_name}: vector {index} must be finite")
                continue
            if not isinstance(code_hex, str) or not _lower_hex(code_hex):
                errors.append(f"{case_name}: codes_hex[{index}] must be lowercase hex")
                continue
            if len(code_hex) != dim * 2:
                errors.append(f"{case_name}: codes_hex[{index}] has wrong width")
                continue
            if not isinstance(decoded_hex_value, str) or not _lower_hex(decoded_hex_value):
                errors.append(f"{case_name}: decoded_hex[{index}] must be lowercase hex")
                continue
            if len(decoded_hex_value) != dim * 8:
                errors.append(f"{case_name}: decoded_hex[{index}] has wrong width")
                continue
            try:
                first = codec.encode(vector)
                second = codec.encode(vector)
                if first != second:
                    errors.append(f"{case_name}: encode {index} is not deterministic")
                    continue
                if first.hex() != code_hex:
                    errors.append(f"{case_name}: encode {index} bytes differ from golden")
                decoded = np.asarray(codec.decode(bytes.fromhex(code_hex)), dtype=float).reshape(-1)
                expected = np.frombuffer(bytes.fromhex(decoded_hex_value), dtype="<f4").astype(float)
                if decoded.shape != (dim,):
                    errors.append(f"{case_name}: decode {index} returned wrong shape")
                elif not np.isfinite(decoded).all():
                    errors.append(f"{case_name}: decode {index} returned non-finite values")
                else:
                    for coordinate, (got, want) in enumerate(zip(decoded, expected)):
                        if not _close(float(got), float(want), TOLERANCE):
                            errors.append(
                                f"{case_name}: decode {index} coordinate {coordinate} mismatch: "
                                f"got {got} expected {want}"
                            )
                            break
            except Exception as error:
                errors.append(f"{case_name}: encode/decode {index} failed: {error}")
    return _check_record(
        "golden_fixture",
        not errors,
        f"golden fixture verified ({details['cases']} cases, {details['vectors']} vectors)"
        if not errors
        else "; ".join(errors[:6]),
        errors=errors,
        **details,
    )


def _lower_hex(value: str) -> bool:
    return bool(value) and len(value) % 2 == 0 and all(
        character in "0123456789abcdef" for character in value
    )


def _expect_raises(callback, exceptions=(Exception,)) -> bool:
    try:
        callback()
    except exceptions:
        return True
    return False


def _fail_closed(codec_cls, dim_multiple: int, golden_file: Path) -> dict:
    import numpy as np

    errors: list[str] = []
    checks = 0
    try:
        fixture = _load_json(golden_file)
        case = fixture["cases"][0]
        manifest = case["manifest"]
        dim = int(manifest["dim"])
        codec = codec_cls(dim)
        if not _expect_raises(lambda: codec.encode([0.0] * dim), (RuntimeError, ValueError)):
            errors.append("encode before fit did not fail")
        if not _expect_raises(lambda: codec.decode(b"\x00" * dim), (RuntimeError, ValueError)):
            errors.append("decode before fit did not fail")
        if not _expect_raises(lambda: codec.describe(), (RuntimeError, ValueError)):
            errors.append("describe before fit did not fail")
        codec.load_fit(manifest)
        vectors = np.asarray(case["fit_vectors"], dtype=float) if case.get("fit_vectors") else np.zeros((4, dim))
        if not _expect_raises(lambda: codec.encode(np.full(dim, np.nan))):
            errors.append("encode accepted NaN")
        if not _expect_raises(lambda: codec.encode(np.full(dim, np.inf))):
            errors.append("encode accepted Infinity")
        if not _expect_raises(lambda: codec.encode(np.zeros(dim + 1))):
            errors.append("encode accepted wrong vector width")
        if not _expect_raises(lambda: codec.encode(np.zeros((dim, 1)))):
            errors.append("encode accepted 2D vector")
        if not _expect_raises(lambda: codec.decode(b"\x00" * (dim + 1))):
            errors.append("decode accepted wrong code width")
        if not _expect_raises(lambda: codec.decode("not bytes")):
            errors.append("decode accepted non-bytes code")
        for bad_dim in (0, -dim, True):
            if not _expect_raises(lambda bad_dim=bad_dim: codec_cls(bad_dim)):
                errors.append(f"constructor accepted bad dim {bad_dim!r}")
        if dim_multiple > 1:
            if not _expect_raises(lambda: codec_cls(dim_multiple + 1)):
                errors.append("constructor accepted non-multiple dim")
        if not _expect_raises(lambda: codec_cls(float(dim))):
            errors.append("constructor accepted float dim")
        fresh = codec_cls(dim)
        for label, callback in (
            ("empty fit", lambda: fresh.fit([])),
            ("NaN fit", lambda: fresh.fit(np.full((2, dim), np.nan))),
            ("wrong fit columns", lambda: fresh.fit(np.zeros((2, dim + 1)))),
            ("1D fit", lambda: fresh.fit(np.zeros(dim))),
        ):
            if not _expect_raises(callback):
                errors.append(f"fit accepted {label}")
        for label, meta in (
            ("short center", {**manifest, "center": manifest["center"][:-1]}),
            ("zero scale", {**manifest, "scale": [0.0] + manifest["scale"][1:]}),
            ("negative scale", {**manifest, "scale": [-1.0] + manifest["scale"][1:]}),
            ("NaN center", {**manifest, "center": [float("nan")] + manifest["center"][1:]}),
            ("wrong codec", {**manifest, "codec": codec_cls.codec_id + "-wrong"}),
            ("wrong width", {**manifest, "code_nbytes": dim + 1}),
        ):
            if not _expect_raises(lambda meta=meta: codec_cls(dim).load_fit(meta)):
                errors.append(f"load_fit accepted {label}")
        checks = 20
    except Exception as error:
        errors.append(f"fail-closed setup failed: {error}")
    return _check_record(
        "fail_closed",
        not errors,
        f"{checks} adversarial checks rejected invalid input" if not errors else "; ".join(errors[:6]),
        errors=errors,
        checks=checks,
    )


def _node_parity(package: Path, golden_file: Path, node: str | None, timeout: int = 120) -> dict:
    errors: list[str] = []
    details: dict = {}
    script = ROOT / "scripts/codec_pilot_node.mjs"
    if not script.is_file():
        errors.append(f"missing Node pilot script: {script}")
        return _check_record("node_parity", False, errors[0], errors=errors)
    if not node or shutil.which(node) is None:
        errors.append(f"node executable not found: {node!r}")
        return _check_record("node_parity", False, errors[0], errors=errors)
    try:
        completed = subprocess.run(
            [node, str(script), "--package", str(package), "--fixture", str(golden_file)],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        errors.append(f"node parity timed out after {timeout}s")
        return _check_record("node_parity", False, errors[0], errors=errors)
    except OSError as error:
        errors.append(f"cannot run node: {error}")
        return _check_record("node_parity", False, errors[0], errors=errors)
    try:
        payload = json.loads(completed.stdout)
    except Exception as error:
        errors.append(
            f"node parity did not emit JSON ({error}); exit={completed.returncode}; "
            f"stderr={completed.stderr.strip()[:500]}"
        )
        return _check_record("node_parity", False, errors[0], errors=errors)
    if not isinstance(payload, dict) or payload.get("schema") != NODE_SCHEMA:
        errors.append(f"node parity report schema must be {NODE_SCHEMA}")
        return _check_record("node_parity", False, errors[0], errors=errors)
    if completed.returncode != 0 or payload.get("failed", 0) != 0 or payload.get("passed", 0) == 0:
        errors.append(f"node parity failed with exit {completed.returncode}")
        for error in payload.get("errors", []):
            errors.append(str(error))
    details = {
        "passed": payload.get("passed", 0),
        "failed": payload.get("failed", 0),
    }
    return _check_record(
        "node_parity",
        not errors,
        f"Node parity and fail-closed checks passed ({details['passed']} checks)"
        if not errors
        else "; ".join(errors[:6]),
        errors=errors,
        **details,
    )


def _registry_check(
    package_codec_id: str,
    codec_cls,
    dim_multiple: int,
    golden_file: Path,
    require_registered: bool,
) -> tuple[dict, str]:
    import numpy as np

    errors: list[str] = []
    status = "unregistered"
    details: dict = {"registered": False, "registry_status": status}
    try:
        from mycelium.store import codec_registry
    except Exception as error:  # pragma: no cover - environment guard
        errors.append(f"cannot import codec registry: {error}")
        return _check_record("registry", False, errors[0], errors=errors), status
    try:
        entry = codec_registry.resolve(package_codec_id)
    except Exception:
        entry = None
    if entry is None:
        if require_registered:
            errors.append(f"codec {package_codec_id!r} is not registered in-process")
        return (
            _check_record(
                "registry",
                not errors,
                f"codec {package_codec_id!r} is unregistered (ready for registry review)"
                if not errors
                else errors[0],
                errors=errors,
                **details,
            ),
            status,
        )
    status = str(getattr(entry, "status", ""))
    details["registered"] = True
    details["registry_status"] = status
    if status not in ("pilot", "experimental", "stable"):
        errors.append(f"registered codec has unsupported status: {status!r}")
    if getattr(entry, "codec_id", None) != package_codec_id:
        errors.append("registry entry id does not match package codec id")
    try:
        fixture = _load_json(golden_file)
        first = fixture["cases"][0]
        manifest = first["manifest"]
        dim = int(manifest["dim"])
        if dim_multiple > 1:
            registered_probe = entry.make(dim_multiple, 6, 5)
            if getattr(registered_probe, "dim", None) != dim_multiple:
                errors.append("registered codec dim_multiple compatibility failed")
        registered_codec = entry.make(dim, 6, 5)
        package_codec = codec_cls(dim)
        package_codec.load_fit(manifest)
        registered_codec.load_fit(manifest)
        for index, (vector, code_hex) in enumerate(zip(first["vectors"], first["codes_hex"])):
            package_code = package_codec.encode(vector)
            registered_code = registered_codec.encode(vector)
            if package_code.hex() != code_hex:
                errors.append(f"package encode {index} differs from golden bytes")
            if registered_code != package_code:
                errors.append(
                    f"registered codec encode {index} differs from package golden bytes"
                )
        registered_decoded = np.asarray(
            registered_codec.decode(bytes.fromhex(first["codes_hex"][0])), dtype=float
        )
        package_decoded = np.asarray(
            package_codec.decode(bytes.fromhex(first["codes_hex"][0])), dtype=float
        )
        if registered_decoded.shape != package_decoded.shape or not np.allclose(
            registered_decoded, package_decoded, rtol=1e-6, atol=1e-8
        ):
            errors.append("registered codec decode differs from package codec")
    except Exception as error:
        errors.append(f"registered codec compatibility check failed: {error}")
    return (
        _check_record(
            "registry",
            not errors,
            f"registered codec {package_codec_id!r} matches the package golden fixture"
            if not errors
            else "; ".join(errors[:6]),
            errors=errors,
            **details,
        ),
        status,
    )


def _docs_check(
    package: Path,
    codec_id: str,
    *,
    skip_docs: bool,
    docs_script: Path,
    timeout: int = 120,
) -> dict:
    errors: list[str] = []
    details: dict = {"package_readme": False, "repo_docs": "skipped" if skip_docs else "pending"}
    readme_path = package / "README.md"
    try:
        readme = readme_path.read_text(encoding="utf-8")
        needles = (codec_id, "scripts/check_codec_pilot.py", "golden.json", "register")
        missing = [needle for needle in needles if needle not in readme]
        if missing:
            errors.append(f"package README is missing: {', '.join(missing)}")
        else:
            details["package_readme"] = True
    except Exception as error:
        errors.append(f"cannot read package README: {error}")
    if not skip_docs:
        try:
            completed = subprocess.run(
                [sys.executable, str(docs_script)],
                cwd=ROOT,
                text=True,
                capture_output=True,
                check=False,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            errors.append(f"repository docs check timed out after {timeout}s")
            details["repo_docs"] = "timeout"
        except OSError as error:
            errors.append(f"cannot run repository docs check: {error}")
            details["repo_docs"] = "error"
        else:
            if completed.returncode == 0:
                details["repo_docs"] = "passed"
            else:
                details["repo_docs"] = "failed"
                tail = "\n".join((completed.stdout + completed.stderr).strip().splitlines()[-4:])
                errors.append(
                    f"repository docs check failed with exit {completed.returncode}: {tail}"
                )
    ok = not errors
    detail = "package README is complete"
    if skip_docs:
        detail += "; repository docs check skipped"
    elif not errors:
        detail += "; repository docs check passed"
    return _check_record(
        "docs",
        ok,
        detail if ok else "; ".join(errors[:4]),
        errors=errors,
        **details,
    )


def _repo_parity(node: str | None, timeout: int = 120) -> dict:
    script = ROOT / "scripts/check_codec_parity.py"
    errors: list[str] = []
    try:
        completed = subprocess.run(
            [
                sys.executable,
                str(script),
                "--all",
                "--json",
                "--node",
                node or "node",
            ],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        errors.append(f"repository parity gate timed out after {timeout}s")
        return _check_record("repo_parity", False, errors[0], errors=errors)
    except OSError as error:
        errors.append(f"cannot run repository parity gate: {error}")
        return _check_record("repo_parity", False, errors[0], errors=errors)
    if completed.returncode != 0:
        errors.append(f"repository parity gate failed with exit {completed.returncode}")
        return _check_record("repo_parity", False, "; ".join(errors), errors=errors)
    try:
        payload = json.loads(completed.stdout)
    except Exception as error:
        errors.append(f"repository parity gate did not emit JSON: {error}")
        return _check_record("repo_parity", False, errors[0], errors=errors)
    if payload.get("schema") != PARITY_SCHEMA or payload.get("failed") != 0:
        errors.append("repository parity gate report is not clean")
    return _check_record(
        "repo_parity",
        not errors,
        f"repository parity gate passed ({payload.get('cases', 0)} cases)"
        if not errors
        else "; ".join(errors),
        errors=errors,
        cases=payload.get("cases", 0),
    )


def run_gate(
    package: Path,
    *,
    require_registered: bool = False,
    node: str | None = "node",
    skip_docs: bool = False,
    repo_parity: bool = False,
    docs_script: Path = ROOT / "scripts/check_docs.py",
) -> dict:
    package = Path(package).resolve()
    checks: list[dict] = []
    codec_id = None
    registry_status = "unknown"
    start = time.monotonic()

    files_check, _ = _package_files(package)
    checks.append(files_check)
    if not files_check["ok"]:
        return _report(package, codec_id, registry_status, checks, start)

    try:
        _module, codec_cls, codec_id, dim_multiple = _load_package_codec(package)
        checks.append(
            _check_record(
                "python_import",
                True,
                f"loaded codec {codec_id} with DIM_MULTIPLE={dim_multiple}",
                codec_id=codec_id,
                dim_multiple=dim_multiple,
            )
        )
    except Exception as error:
        checks.append(
            _check_record(
                "python_import", False, f"cannot load python_codec.py: {error}", errors=[str(error)]
            )
        )
        return _report(package, codec_id, registry_status, checks, start)

    golden_file = package / "golden.json"
    checks.append(_python_contract(codec_cls, codec_id, golden_file))
    checks.append(_starter_tests(package))
    checks.append(_golden_fixture(codec_cls, codec_id, dim_multiple, golden_file))
    checks.append(_fail_closed(codec_cls, dim_multiple, golden_file))
    checks.append(_node_parity(package, golden_file, node))
    registry_check, registry_status = _registry_check(
        codec_id, codec_cls, dim_multiple, golden_file, require_registered
    )
    checks.append(registry_check)
    checks.append(_docs_check(package, codec_id, skip_docs=skip_docs, docs_script=docs_script))
    if repo_parity:
        checks.append(_repo_parity(node))
    return _report(package, codec_id, registry_status, checks, start)


def _report(
    package: Path, codec_id: str | None, registry_status: str, checks: list[dict], start: float
) -> dict:
    errors = []
    for check in checks:
        for error in check.get("errors", []):
            errors.append(f"{check['name']}: {error}")
    ok = all(check.get("ok") for check in checks) and bool(checks)
    return {
        "schema": SCHEMA,
        "ok": ok,
        "package": str(package),
        "codec_id": codec_id,
        "registry_status": registry_status,
        "checks": checks,
        "errors": errors,
        "duration_ms": round((time.monotonic() - start) * 1000.0, 2),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--package", required=True, type=Path, help="scaffold package directory")
    parser.add_argument(
        "--require-registered",
        action="store_true",
        help="fail unless the codec id is already registered in-process",
    )
    parser.add_argument(
        "--repo",
        action="store_true",
        help="also run scripts/check_codec_parity.py --all --json",
    )
    parser.add_argument(
        "--skip-docs",
        action="store_true",
        help="skip the repository docs check (development only; readiness runs keep it on)",
    )
    parser.add_argument("--node", default="node", help="Node executable (default: node)")
    parser.add_argument("--json", action="store_true", help="emit one JSON object")
    args = parser.parse_args(argv)
    report = run_gate(
        args.package,
        require_registered=args.require_registered,
        node=args.node,
        skip_docs=args.skip_docs,
        repo_parity=args.repo,
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for check in report["checks"]:
            state = "PASS" if check["ok"] else "FAIL"
            print(f"{state} {check['name']}: {check.get('detail', '')}")
            for error in check.get("errors", [])[:4]:
                print(f"  - {error}")
        print(
            f"{'PASS' if report['ok'] else 'FAIL'} codec pilot gate: "
            f"{len(report['checks'])} checks, {len(report['errors'])} errors"
        )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
