from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scripts.verify_release import (
    VerificationError,
    sha256_file,
    sha512_integrity,
    verify_crates,
    verify_native,
    verify_npm,
    verify_once,
    verify_python,
    verify_with_retry,
)

VERSION = "0.3.0"
NATIVE_NAMES = (
    "mycelium_db_native-0.3.0-cp311-abi3-manylinux2014_x86_64.whl",
    "mycelium_db_native-0.3.0-cp311-abi3-manylinux2014_aarch64.whl",
    "mycelium_db_native-0.3.0-cp311-abi3-macosx_11_0_arm64.whl",
    "mycelium_db_native-0.3.0-cp311-abi3-win_amd64.whl",
)


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _pypi_payload(files: dict[str, Path]) -> dict:
    return {
        "releases": {
            VERSION: [
                {"filename": name, "digests": {"sha256": sha256_file(path)}}
                for name, path in files.items()
            ]
        }
    }


def _native_payload(files: dict[str, Path]) -> dict:
    return _pypi_payload(files)


def test_verify_python_matches_registry_hashes(tmp_path):
    wheel = _write(tmp_path / "mycelium_db-0.3.0-py3-none-any.whl", b"wheel")
    sdist = _write(tmp_path / "mycelium_db-0.3.0.tar.gz", b"sdist")
    payload = _pypi_payload({wheel.name: wheel, sdist.name: sdist})

    verify_python(VERSION, tmp_path, fetch=lambda _url: payload)


def test_verify_python_rejects_a_changed_hash(tmp_path):
    wheel = _write(tmp_path / "mycelium_db-0.3.0-py3-none-any.whl", b"wheel")
    sdist = _write(tmp_path / "mycelium_db-0.3.0.tar.gz", b"sdist")
    payload = _pypi_payload({wheel.name: wheel, sdist.name: sdist})
    payload["releases"][VERSION][0]["digests"]["sha256"] = "0" * 64

    with pytest.raises(VerificationError, match="sha256"):
        verify_python(VERSION, tmp_path, fetch=lambda _url: payload)


def test_verify_native_requires_every_platform_and_hash(tmp_path):
    files = {
        name: _write(tmp_path / name, name.encode())
        for name in NATIVE_NAMES
    }
    payload = _native_payload(files)

    verify_native(VERSION, tmp_path, fetch=lambda _url: payload)

    (tmp_path / NATIVE_NAMES[-1]).unlink()
    with pytest.raises(VerificationError, match="windows-x86_64"):
        verify_native(VERSION, tmp_path, fetch=lambda _url: payload)


def test_verify_npm_compares_sha512_integrity(tmp_path):
    tarball = _write(tmp_path / f"mycelium-db-{VERSION}.tgz", b"tarball")
    payload = {"dist": {"integrity": sha512_integrity(tarball)}}

    verify_npm(VERSION, tmp_path, fetch=lambda _url: payload)

    payload["dist"]["integrity"] = "sha512-AAAA"
    with pytest.raises(VerificationError, match="integrity"):
        verify_npm(VERSION, tmp_path, fetch=lambda _url: payload)


def test_verify_crates_compares_sha256(tmp_path):
    crate = _write(tmp_path / f"mycelium-db-{VERSION}.crate", b"crate")
    payload = {"version": {"checksum": hashlib.sha256(b"crate").hexdigest()}}

    verify_crates(VERSION, tmp_path, fetch=lambda _url: payload)

    payload["version"]["checksum"] = "0" * 64
    with pytest.raises(VerificationError, match="checksum"):
        verify_crates(VERSION, tmp_path, fetch=lambda _url: payload)


def test_verify_once_reports_every_registry(tmp_path, capsys):
    wheel = _write(tmp_path / "python/mycelium_db-0.3.0-py3-none-any.whl", b"wheel")
    sdist = _write(tmp_path / "python/mycelium_db-0.3.0.tar.gz", b"sdist")
    native = {
        name: _write(tmp_path / "native" / name, name.encode())
        for name in NATIVE_NAMES
    }
    tarball = _write(tmp_path / "npm" / f"mycelium-db-{VERSION}.tgz", b"tarball")
    crate = _write(tmp_path / "crate" / f"mycelium-db-{VERSION}.crate", b"crate")

    def fetch(url: str) -> dict:
        if "mycelium-db-native" in url:
            return _native_payload(native)
        if "registry.npmjs.org" in url:
            return {"dist": {"integrity": sha512_integrity(tarball)}}
        if "crates.io" in url:
            return {"version": {"checksum": hashlib.sha256(b"crate").hexdigest()}}
        return _pypi_payload({wheel.name: wheel, sdist.name: sdist})

    errors = verify_once(
        VERSION,
        python_dist=tmp_path / "python",
        native_dist=tmp_path / "native",
        npm_dist=tmp_path / "npm",
        crate_dist=tmp_path / "crate",
        fetch=fetch,
    )

    assert errors == []
    output = capsys.readouterr().out
    for registry in ("PyPI", "native PyPI", "npm", "crates.io"):
        assert registry in output


def test_verify_with_retry_exits_nonzero_on_a_hash_mismatch(tmp_path):
    wheel = _write(tmp_path / "python/mycelium_db-0.3.0-py3-none-any.whl", b"wheel")
    sdist = _write(tmp_path / "python/mycelium_db-0.3.0.tar.gz", b"sdist")
    native = {
        name: _write(tmp_path / "native" / name, name.encode())
        for name in NATIVE_NAMES
    }
    tarball = _write(tmp_path / "npm" / f"mycelium-db-{VERSION}.tgz", b"tarball")
    crate = _write(tmp_path / "crate" / f"mycelium-db-{VERSION}.crate", b"crate")
    bad_pypi = _pypi_payload({wheel.name: wheel, sdist.name: sdist})
    bad_pypi["releases"][VERSION][0]["digests"]["sha256"] = "0" * 64

    def fetch(url: str) -> dict:
        if "mycelium-db-native" in url:
            return _native_payload(native)
        if "registry.npmjs.org" in url:
            return {"dist": {"integrity": sha512_integrity(tarball)}}
        if "crates.io" in url:
            return {"version": {"checksum": hashlib.sha256(b"crate").hexdigest()}}
        return bad_pypi

    status = verify_with_retry(
        VERSION,
        python_dist=tmp_path / "python",
        native_dist=tmp_path / "native",
        npm_dist=tmp_path / "npm",
        crate_dist=tmp_path / "crate",
        wait=0,
        interval=0,
        fetch=fetch,
    )

    assert status == 1
